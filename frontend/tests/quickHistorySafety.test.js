// 快速历史安全预算（H2）纯规则：闭集响应、严格请求体、失败分类与准入说明。
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import {
  CAPTURE_ADMISSION_LABELS,
  RESTORE_ADMISSION_LABELS,
  buildSafetyBody,
  describeSafetyFacts,
  describeSafetySaveFailure,
  isOwnSafetyResult,
  isSafetyView,
  needsOverUsageConfirmation,
  readSafetyLimit,
  safetyForm,
} from '../src/composables/quickHistorySafety.js';

const MIB = 1_000_000;

function view(overrides = {}) {
  return {
    accounting_state: 'valid',
    configured: true,
    scheduled_limit_bytes: 10 * MIB,
    protection_limit_bytes: 20 * MIB,
    scheduled_stored_bytes: 3 * MIB,
    protection_stored_bytes: 4 * MIB,
    scheduled_snapshot_count: 5,
    protection_snapshot_count: 2,
    scheduled_headroom_bytes: 7 * MIB,
    protection_headroom_bytes: 16 * MIB,
    capture_admission: 'advisory_ready',
    restore_admission: 'advisory_ready',
    observed_capture_pauses: { scheduled_limit_count: 0, protection_reserve_count: 0, latest_checked_at: null },
    ...overrides,
  };
}

describe('安全预算闭集视图', () => {
  it('一组合法视图通过，代码集与服务器封闭 DTO 一致', () => {
    assert.equal(isSafetyView(view()), true);
    assert.deepEqual(Object.keys(CAPTURE_ADMISSION_LABELS).sort(), [
      'accounting_unavailable',
      'advisory_ready',
      'observed_protection_reserve',
      'observed_scheduled_limit',
      'protection_reserve',
      'scheduled_limit',
      'storage_floor',
      'storage_unavailable',
      'unconfigured',
    ]);
    assert.ok(Object.isFrozen(RESTORE_ADMISSION_LABELS));
  });

  it('核逄不可用时预算/用量必须为 NULL 且两个准入都为 accounting_unavailable', () => {
    const unavailable = view({
      accounting_state: 'unavailable',
      configured: null,
      scheduled_limit_bytes: null,
      protection_limit_bytes: null,
      scheduled_stored_bytes: null,
      protection_stored_bytes: null,
      scheduled_snapshot_count: null,
      protection_snapshot_count: null,
      scheduled_headroom_bytes: null,
      protection_headroom_bytes: null,
      capture_admission: 'accounting_unavailable',
      restore_admission: 'accounting_unavailable',
      observed_capture_pauses: null,
    });
    assert.equal(isSafetyView(unavailable), true);
    assert.equal(isSafetyView({ ...unavailable, configured: true }), false);
    assert.equal(isSafetyView({ ...unavailable, capture_admission: 'advisory_ready' }), false);
    assert.equal(isSafetyView({ ...unavailable, scheduled_limit_bytes: 1 }), false);
    assert.equal(isSafetyView({ ...unavailable, observed_capture_pauses: { scheduled_limit_count: 0 } }), false);
  });

  it('未知代码、错误类型和缺失字段都不通过', () => {
    for (const broken of [
      view({ capture_admission: 'readyish' }),
      view({ restore_admission: null }),
      view({ accounting_state: 'worse' }),
      view({ scheduled_limit_bytes: '10' }),
      view({ protection_stored_bytes: -1 }),
      view({ configured: 'true' }),
      view({ observed_capture_pauses: null }),
      view({
        observed_capture_pauses: { scheduled_limit_count: -1, protection_reserve_count: 0, latest_checked_at: null },
      }),
      {},
      null,
    ]) {
      assert.equal(isSafetyView(broken), false);
    }
  });
});

describe('安全预算严格请求体', () => {
  it('正整数解析：空值不是无限，前导零/小数/0 均无效', () => {
    assert.deepEqual(readSafetyLimit('1048576'), { value: 1048576, error: '' });
    assert.equal(readSafetyLimit('').value, null);
    assert.notEqual(readSafetyLimit('0').error, '');
    assert.notEqual(readSafetyLimit('01').error, '');
    assert.notEqual(readSafetyLimit('1.5').error, '');
    assert.notEqual(readSafetyLimit('  -2 ').error, '');
    assert.notEqual(readSafetyLimit('9007199254740992').error, '');
  });

  it('表单默认从视图读取并原样回填', () => {
    assert.deepEqual(safetyForm(view()), { scheduledLimit: '10000000', protectionLimit: '20000000' });
    assert.deepEqual(safetyForm({ ...view(), scheduled_limit_bytes: null }), {
      scheduledLimit: '',
      protectionLimit: '20000000',
    });
  });

  it('请求体必须是完整闭集：两项正整数与显式布尔确认', () => {
    assert.deepEqual(buildSafetyBody({ scheduledLimit: '10', protectionLimit: '20' }, true), {
      body: { scheduled_limit_bytes: 10, protection_limit_bytes: 20, confirm_over_usage_pause: true },
      errors: [],
    });
    assert.equal(buildSafetyBody({ scheduledLimit: '', protectionLimit: '20' }, false).body, null);
    assert.equal(buildSafetyBody({ scheduledLimit: '10', protectionLimit: '20' }, 'true').body, null);
  });

  it('任一提交预算低于服务器当前用量才需要确认', () => {
    assert.equal(
      needsOverUsageConfirmation(view(), { scheduled_limit_bytes: 3 * MIB, protection_limit_bytes: 4 * MIB }),
      false,
    );
    assert.equal(
      needsOverUsageConfirmation(view(), { scheduled_limit_bytes: 3 * MIB - 1, protection_limit_bytes: 4 * MIB }),
      true,
    );
    assert.equal(needsOverUsageConfirmation(null, { scheduled_limit_bytes: 1, protection_limit_bytes: 1 }), false);
  });
});

describe('安全预算展示与失败分类', () => {
  it('未配置时说明会自动暂停，且不提供无限承诺', () => {
    const lines = describeSafetyFacts({
      ...view(),
      configured: false,
      scheduled_limit_bytes: null,
      protection_limit_bytes: null,
      scheduled_headroom_bytes: null,
      protection_headroom_bytes: null,
      capture_admission: 'unconfigured',
      restore_admission: 'unconfigured',
    });
    const joined = lines.join('\n');
    assert.match(joined, /未配置/);
    assert.match(joined, /暂停/);
    assert.match(joined, /实际准入仍按本次快照判断|尚未配置/, 'no guarantee wording');
  });

  it('观测暂停说明含项目数与时间，且措辞不是“当前一定失败”', () => {
    const lines = describeSafetyFacts(
      view({
        capture_admission: 'observed_scheduled_limit',
        observed_capture_pauses: {
          scheduled_limit_count: 2,
          protection_reserve_count: 0,
          latest_checked_at: '2026-12-07T03:00:00.000000Z',
        },
      }),
    );
    const joined = lines.join('\n');
    assert.match(joined, /最近检查因预算暂停/);
    assert.match(joined, /2 个项目/);
    assert.match(joined, /预算变更后以下一轮检查为准/);
  });

  it('保存失败分类：未知与 5xx 一律未确认，409 已知代码明确未保存', () => {
    assert.equal(describeSafetySaveFailure({ status: 401 }).kind, 'access');
    assert.equal(describeSafetySaveFailure({ status: 403 }).kind, 'access');
    const busy = describeSafetySaveFailure({ status: 409, code: 'QUICK_SAFETY_BUSY' });
    assert.equal(busy.kind, 'refused');
    assert.match(busy.message, /未保存/);
    const unknown = describeSafetySaveFailure({ status: 500 });
    assert.equal(unknown.kind, 'unknown');
    assert.match(unknown.message, /不会自动重发/);
    assert.equal(describeSafetySaveFailure(undefined).kind, 'unknown');
    assert.equal(describeSafetySaveFailure({ status: 409, code: 'SOMETHING_ELSE' }).kind, 'unknown');
  });

  it('视图边界：缺字段、已知排除分支和非对象都不通过', () => {
    for (const broken of [
      { ...view(), accounting_state: undefined },
      {
        ...view(),
        observed_capture_pauses: { scheduled_limit_count: 0, protection_reserve_count: 0, latest_checked_at: 5 },
      },
      view({ observed_capture_pauses: { scheduled_limit_count: 0, protection_reserve_count: 0 } }),
    ]) {
      assert.equal(isSafetyView(broken), false);
    }
  });

  it('逐项拒绝非闭集视图的每个错误分支', () => {
    assert.equal(isSafetyView(null), false);
    assert.equal(isSafetyView(42), false);
    assert.equal(isSafetyView(view({ accounting_state: 'unknown' })), false);
    assert.equal(isSafetyView(view({ scheduled_headroom_bytes: '7' })), false);
    assert.equal(isSafetyView(view({ protection_snapshot_count: -1 })), false);
    assert.equal(isSafetyView(view({ configured: 1 })), false);
    assert.equal(isSafetyView(view({ capture_admission: 'nope' })), false);
    assert.equal(isSafetyView(view({ restore_admission: 'nope' })), false);
    assert.equal(isSafetyView(view({ scheduled_limit_bytes: 0 })), false);
    assert.equal(isSafetyView(view({ observed_capture_pauses: undefined })), false);
    assert.equal(
      isSafetyView(
        view({
          observed_capture_pauses: { scheduled_limit_count: 0, protection_reserve_count: 1.5, latest_checked_at: null },
        }),
      ),
      false,
    );
  });

  it('核算不可用视图里出现数字即拒绝', () => {
    const unavailable = view({
      accounting_state: 'unavailable',
      configured: null,
      scheduled_limit_bytes: null,
      protection_limit_bytes: null,
      scheduled_stored_bytes: null,
      protection_stored_bytes: null,
      scheduled_snapshot_count: null,
      protection_snapshot_count: null,
      scheduled_headroom_bytes: null,
      protection_headroom_bytes: null,
      capture_admission: 'accounting_unavailable',
      restore_admission: 'accounting_unavailable',
      observed_capture_pauses: null,
    });
    assert.equal(isSafetyView(unavailable), true);
    assert.equal(isSafetyView({ ...unavailable, scheduled_stored_bytes: 1 }), false);
    assert.equal(isSafetyView({ ...unavailable, configured: true }), false);
  });

  it('请求体错误分别指出定时/保护/确认项，且都拒绝', () => {
    const bad = buildSafetyBody({ scheduledLimit: 'x', protectionLimit: '0' }, 'yes');
    assert.equal(bad.body, null);
    assert.ok(bad.errors.some((e) => e.startsWith('定时快照预算')));
    assert.ok(bad.errors.some((e) => e.startsWith('保护快照预算')));
    assert.ok(bad.errors.some((e) => e.includes('确认项')));
    assert.deepEqual(readSafetyLimit('  ').value, null);
  });

  it('失败分类 4xx 非 409 与 409 未知代码', () => {
    const bad = describeSafetySaveFailure({ status: 422 });
    assert.equal(bad.kind, 'refused');
    assert.match(bad.message, /未保存/);
    assert.equal(describeSafetySaveFailure({ status: 409, code: 'OTHER' }).kind, 'unknown');
    const noMessage = describeSafetySaveFailure({ status: 401 });
    assert.equal(noMessage.kind, 'access');
  });

  it('未配置与核算不可用的展示分别只说明暂停和不可用', () => {
    const unavailable = describeSafetyFacts({
      accounting_state: 'unavailable',
      configured: null,
      scheduled_limit_bytes: null,
      protection_limit_bytes: null,
      scheduled_stored_bytes: null,
      protection_stored_bytes: null,
      scheduled_snapshot_count: null,
      protection_snapshot_count: null,
      scheduled_headroom_bytes: null,
      protection_headroom_bytes: null,
      capture_admission: 'accounting_unavailable',
      restore_admission: 'accounting_unavailable',
      observed_capture_pauses: null,
    });
    assert.equal(unavailable.length, 1);
    assert.match(unavailable[0], /核算不可用/);
  });

  it('200 与请求一致才算本次保存已确认', () => {
    const body = { scheduled_limit_bytes: 10 * MIB, protection_limit_bytes: 20 * MIB, confirm_over_usage_pause: false };
    assert.equal(isOwnSafetyResult(view(), body), true);
    assert.equal(isOwnSafetyResult(view(), { ...body, scheduled_limit_bytes: 11 * MIB }), false);
  });
});

describe('F7 响应判别一致性', () => {
  it('configured 与预算显隐矛盾时 isSafetyView 拒绝', () => {
    // configured=false 但预算仍为数字：判别符与配对标量不一致。
    assert.equal(isSafetyView(view({ configured: false })), false);
    // configured=true 但预算为 NULL：宣称已配置却没有限制值。
    assert.equal(isSafetyView(view({ scheduled_limit_bytes: null, protection_limit_bytes: null })), false);
    // 两个限制只给了一个：配对不完整。
    assert.equal(isSafetyView(view({ protection_limit_bytes: null })), false);
    assert.equal(isSafetyView(view({ scheduled_limit_bytes: null })), false);
  });

  it('准入代码与 configured 矛盾时 isSafetyView 拒绝', () => {
    assert.equal(isSafetyView(view({ configured: false, capture_admission: 'unconfigured' })), false);
    assert.equal(isSafetyView(view({ configured: true, capture_admission: 'unconfigured' })), false);
    assert.equal(isSafetyView(view({ configured: true, restore_admission: 'unconfigured' })), false);
  });

  it('合法已配置/未配置视图仍通过', () => {
    assert.equal(isSafetyView(view()), true);
    assert.equal(
      isSafetyView(
        view({
          configured: false,
          scheduled_limit_bytes: null,
          protection_limit_bytes: null,
          scheduled_headroom_bytes: null,
          protection_headroom_bytes: null,
          capture_admission: 'unconfigured',
          restore_admission: 'unconfigured',
        }),
      ),
      true,
    );
  });

  it('malformed 200 与请求的预算一致时仍不得确认保存', () => {
    const body = { scheduled_limit_bytes: 100, protection_limit_bytes: 200, confirm_over_usage_pause: false };
    const contradictory = view({
      configured: false,
      scheduled_limit_bytes: 100,
      protection_limit_bytes: 200,
      scheduled_headroom_bytes: 100,
      protection_headroom_bytes: 200,
    });
    assert.equal(isOwnSafetyResult(contradictory, body), false);
  });
});

describe('F7r2 余下判别空洞', () => {
  it('valid 核算下用量/计数为 NULL 时 isSafetyView 拒绝', () => {
    for (const name of [
      'scheduled_stored_bytes',
      'protection_stored_bytes',
      'scheduled_snapshot_count',
      'protection_snapshot_count',
    ]) {
      assert.equal(isSafetyView(view({ [name]: null })), false, name);
    }
  });

  it('valid 核算下 accounting_unavailable 准入被拒绝', () => {
    assert.equal(isSafetyView(view({ capture_admission: 'accounting_unavailable' })), false);
    assert.equal(isSafetyView(view({ restore_admission: 'accounting_unavailable' })), false);
  });

  it('unavailable 核算下用量/计数非 NULL 时 isSafetyView 拒绝', () => {
    const base = view({
      accounting_state: 'unavailable',
      configured: null,
      scheduled_limit_bytes: null,
      protection_limit_bytes: null,
      scheduled_stored_bytes: null,
      protection_stored_bytes: null,
      scheduled_snapshot_count: null,
      protection_snapshot_count: null,
      scheduled_headroom_bytes: null,
      protection_headroom_bytes: null,
      capture_admission: 'accounting_unavailable',
      restore_admission: 'accounting_unavailable',
      observed_capture_pauses: null,
    });
    assert.equal(isSafetyView(base), true);
    assert.equal(isSafetyView({ ...base, protection_snapshot_count: 0 }), false);
    assert.equal(isSafetyView({ ...base, protection_headroom_bytes: 0 }), false);
    // Exact documented limit/headroom truth is preserved for valid configured views.
    assert.equal(isSafetyView(view()), true);
  });

  it('三个残留 malformed 200 与请求限额一致时仍不得确认保存', () => {
    const body = { scheduled_limit_bytes: 10 * MIB, protection_limit_bytes: 20 * MIB, confirm_over_usage_pause: false };
    const nullHeadroom = view({ scheduled_headroom_bytes: null });
    const nullUsage = view({ scheduled_stored_bytes: null });
    const unavailableAdmission = view({ restore_admission: 'accounting_unavailable' });
    for (const malformed of [nullHeadroom, nullUsage, unavailableAdmission]) {
      assert.equal(isSafetyView(malformed), false);
      assert.equal(isOwnSafetyResult(malformed, body), false);
    }
  });
});

// F7 round3: response-internal consistency. Positive control is A's immutable producer oracle
// (repair-3/producer-cases.json, SHA256 6df6ff32e4eb4c25408cb6be7b40f2310e3062bbe34f9ad2d0a710fadb76e02a,
// 27 cases from the unchanged backend `_view`); embedded here so tests never read /tmp or a live backend.
const PRODUCER_POSITIVES = [
  {
    name: 'unavailable',
    response: {
      accounting_state: 'unavailable',
      configured: null,
      scheduled_limit_bytes: null,
      protection_limit_bytes: null,
      scheduled_stored_bytes: null,
      protection_stored_bytes: null,
      scheduled_snapshot_count: null,
      protection_snapshot_count: null,
      scheduled_headroom_bytes: null,
      protection_headroom_bytes: null,
      capture_admission: 'accounting_unavailable',
      restore_admission: 'accounting_unavailable',
      observed_capture_pauses: null,
    },
  },
  {
    name: 'unconfigured-empty',
    response: {
      accounting_state: 'valid',
      configured: false,
      scheduled_limit_bytes: null,
      protection_limit_bytes: null,
      scheduled_stored_bytes: 0,
      protection_stored_bytes: 0,
      scheduled_snapshot_count: 0,
      protection_snapshot_count: 0,
      scheduled_headroom_bytes: null,
      protection_headroom_bytes: null,
      capture_admission: 'unconfigured',
      restore_admission: 'unconfigured',
      observed_capture_pauses: { scheduled_limit_count: 0, protection_reserve_count: 0, latest_checked_at: null },
    },
  },
  {
    name: 'unconfigured-retained-usage',
    response: {
      accounting_state: 'valid',
      configured: false,
      scheduled_limit_bytes: null,
      protection_limit_bytes: null,
      scheduled_stored_bytes: 90,
      protection_stored_bytes: 30,
      scheduled_snapshot_count: 1,
      protection_snapshot_count: 1,
      scheduled_headroom_bytes: null,
      protection_headroom_bytes: null,
      capture_admission: 'unconfigured',
      restore_admission: 'unconfigured',
      observed_capture_pauses: { scheduled_limit_count: 0, protection_reserve_count: 0, latest_checked_at: null },
    },
  },
  {
    name: 'configured-ready',
    response: {
      accounting_state: 'valid',
      configured: true,
      scheduled_limit_bytes: 100,
      protection_limit_bytes: 200,
      scheduled_stored_bytes: 0,
      protection_stored_bytes: 0,
      scheduled_snapshot_count: 0,
      protection_snapshot_count: 0,
      scheduled_headroom_bytes: 100,
      protection_headroom_bytes: 200,
      capture_admission: 'advisory_ready',
      restore_admission: 'advisory_ready',
      observed_capture_pauses: { scheduled_limit_count: 0, protection_reserve_count: 0, latest_checked_at: null },
    },
  },
  {
    name: 'configured-storage-unknown',
    response: {
      accounting_state: 'valid',
      configured: true,
      scheduled_limit_bytes: 100,
      protection_limit_bytes: 200,
      scheduled_stored_bytes: 0,
      protection_stored_bytes: 0,
      scheduled_snapshot_count: 0,
      protection_snapshot_count: 0,
      scheduled_headroom_bytes: 100,
      protection_headroom_bytes: 200,
      capture_admission: 'storage_unavailable',
      restore_admission: 'storage_unavailable',
      observed_capture_pauses: { scheduled_limit_count: 0, protection_reserve_count: 0, latest_checked_at: null },
    },
  },
  {
    name: 'configured-floor-short',
    response: {
      accounting_state: 'valid',
      configured: true,
      scheduled_limit_bytes: 100,
      protection_limit_bytes: 200,
      scheduled_stored_bytes: 0,
      protection_stored_bytes: 0,
      scheduled_snapshot_count: 0,
      protection_snapshot_count: 0,
      scheduled_headroom_bytes: 100,
      protection_headroom_bytes: 200,
      capture_admission: 'storage_floor',
      restore_admission: 'storage_floor',
      observed_capture_pauses: { scheduled_limit_count: 0, protection_reserve_count: 0, latest_checked_at: null },
    },
  },
  {
    name: 'configured-unused-reserve-short',
    response: {
      accounting_state: 'valid',
      configured: true,
      scheduled_limit_bytes: 100,
      protection_limit_bytes: 200,
      scheduled_stored_bytes: 0,
      protection_stored_bytes: 0,
      scheduled_snapshot_count: 0,
      protection_snapshot_count: 0,
      scheduled_headroom_bytes: 100,
      protection_headroom_bytes: 200,
      capture_admission: 'protection_reserve',
      restore_admission: 'advisory_ready',
      observed_capture_pauses: { scheduled_limit_count: 0, protection_reserve_count: 0, latest_checked_at: null },
    },
  },
  {
    name: 'configured-unused-reserve-equality',
    response: {
      accounting_state: 'valid',
      configured: true,
      scheduled_limit_bytes: 100,
      protection_limit_bytes: 200,
      scheduled_stored_bytes: 0,
      protection_stored_bytes: 0,
      scheduled_snapshot_count: 0,
      protection_snapshot_count: 0,
      scheduled_headroom_bytes: 100,
      protection_headroom_bytes: 200,
      capture_admission: 'advisory_ready',
      restore_admission: 'advisory_ready',
      observed_capture_pauses: { scheduled_limit_count: 0, protection_reserve_count: 0, latest_checked_at: null },
    },
  },
  {
    name: 'scheduled-full-ready-restore',
    response: {
      accounting_state: 'valid',
      configured: true,
      scheduled_limit_bytes: 100,
      protection_limit_bytes: 200,
      scheduled_stored_bytes: 100,
      protection_stored_bytes: 0,
      scheduled_snapshot_count: 1,
      protection_snapshot_count: 0,
      scheduled_headroom_bytes: 0,
      protection_headroom_bytes: 200,
      capture_admission: 'scheduled_limit',
      restore_admission: 'advisory_ready',
      observed_capture_pauses: { scheduled_limit_count: 0, protection_reserve_count: 0, latest_checked_at: null },
    },
  },
  {
    name: 'scheduled-full-unknown-restore',
    response: {
      accounting_state: 'valid',
      configured: true,
      scheduled_limit_bytes: 100,
      protection_limit_bytes: 200,
      scheduled_stored_bytes: 100,
      protection_stored_bytes: 0,
      scheduled_snapshot_count: 1,
      protection_snapshot_count: 0,
      scheduled_headroom_bytes: 0,
      protection_headroom_bytes: 200,
      capture_admission: 'scheduled_limit',
      restore_admission: 'storage_unavailable',
      observed_capture_pauses: { scheduled_limit_count: 0, protection_reserve_count: 0, latest_checked_at: null },
    },
  },
  {
    name: 'scheduled-full-floor-restore',
    response: {
      accounting_state: 'valid',
      configured: true,
      scheduled_limit_bytes: 100,
      protection_limit_bytes: 200,
      scheduled_stored_bytes: 100,
      protection_stored_bytes: 0,
      scheduled_snapshot_count: 1,
      protection_snapshot_count: 0,
      scheduled_headroom_bytes: 0,
      protection_headroom_bytes: 200,
      capture_admission: 'scheduled_limit',
      restore_admission: 'storage_floor',
      observed_capture_pauses: { scheduled_limit_count: 0, protection_reserve_count: 0, latest_checked_at: null },
    },
  },
  {
    name: 'protection-full-ready-capture',
    response: {
      accounting_state: 'valid',
      configured: true,
      scheduled_limit_bytes: 100,
      protection_limit_bytes: 200,
      scheduled_stored_bytes: 0,
      protection_stored_bytes: 200,
      scheduled_snapshot_count: 0,
      protection_snapshot_count: 1,
      scheduled_headroom_bytes: 100,
      protection_headroom_bytes: 0,
      capture_admission: 'advisory_ready',
      restore_admission: 'protection_limit',
      observed_capture_pauses: { scheduled_limit_count: 0, protection_reserve_count: 0, latest_checked_at: null },
    },
  },
  {
    name: 'protection-full-unknown-capture',
    response: {
      accounting_state: 'valid',
      configured: true,
      scheduled_limit_bytes: 100,
      protection_limit_bytes: 200,
      scheduled_stored_bytes: 0,
      protection_stored_bytes: 200,
      scheduled_snapshot_count: 0,
      protection_snapshot_count: 1,
      scheduled_headroom_bytes: 100,
      protection_headroom_bytes: 0,
      capture_admission: 'storage_unavailable',
      restore_admission: 'protection_limit',
      observed_capture_pauses: { scheduled_limit_count: 0, protection_reserve_count: 0, latest_checked_at: null },
    },
  },
  {
    name: 'protection-full-floor-capture',
    response: {
      accounting_state: 'valid',
      configured: true,
      scheduled_limit_bytes: 100,
      protection_limit_bytes: 200,
      scheduled_stored_bytes: 0,
      protection_stored_bytes: 200,
      scheduled_snapshot_count: 0,
      protection_snapshot_count: 1,
      scheduled_headroom_bytes: 100,
      protection_headroom_bytes: 0,
      capture_admission: 'storage_floor',
      restore_admission: 'protection_limit',
      observed_capture_pauses: { scheduled_limit_count: 0, protection_reserve_count: 0, latest_checked_at: null },
    },
  },
  {
    name: 'both-full-storage-unknown',
    response: {
      accounting_state: 'valid',
      configured: true,
      scheduled_limit_bytes: 100,
      protection_limit_bytes: 200,
      scheduled_stored_bytes: 100,
      protection_stored_bytes: 200,
      scheduled_snapshot_count: 1,
      protection_snapshot_count: 1,
      scheduled_headroom_bytes: 0,
      protection_headroom_bytes: 0,
      capture_admission: 'scheduled_limit',
      restore_admission: 'protection_limit',
      observed_capture_pauses: { scheduled_limit_count: 0, protection_reserve_count: 0, latest_checked_at: null },
    },
  },
  {
    name: 'both-over-used',
    response: {
      accounting_state: 'valid',
      configured: true,
      scheduled_limit_bytes: 100,
      protection_limit_bytes: 200,
      scheduled_stored_bytes: 110,
      protection_stored_bytes: 210,
      scheduled_snapshot_count: 1,
      protection_snapshot_count: 1,
      scheduled_headroom_bytes: 0,
      protection_headroom_bytes: 0,
      capture_admission: 'scheduled_limit',
      restore_admission: 'protection_limit',
      observed_capture_pauses: { scheduled_limit_count: 0, protection_reserve_count: 0, latest_checked_at: null },
    },
  },
  {
    name: 'safe-integer-max-ready',
    response: {
      accounting_state: 'valid',
      configured: true,
      scheduled_limit_bytes: 9007199254740991,
      protection_limit_bytes: 9007199254740991,
      scheduled_stored_bytes: 0,
      protection_stored_bytes: 0,
      scheduled_snapshot_count: 0,
      protection_snapshot_count: 0,
      scheduled_headroom_bytes: 9007199254740991,
      protection_headroom_bytes: 9007199254740991,
      capture_admission: 'advisory_ready',
      restore_admission: 'advisory_ready',
      observed_capture_pauses: { scheduled_limit_count: 0, protection_reserve_count: 0, latest_checked_at: null },
    },
  },
  {
    name: 'safe-integer-max-full',
    response: {
      accounting_state: 'valid',
      configured: true,
      scheduled_limit_bytes: 9007199254740991,
      protection_limit_bytes: 9007199254740991,
      scheduled_stored_bytes: 9007199254740991,
      protection_stored_bytes: 9007199254740991,
      scheduled_snapshot_count: 1,
      protection_snapshot_count: 1,
      scheduled_headroom_bytes: 0,
      protection_headroom_bytes: 0,
      capture_admission: 'scheduled_limit',
      restore_admission: 'protection_limit',
      observed_capture_pauses: { scheduled_limit_count: 0, protection_reserve_count: 0, latest_checked_at: null },
    },
  },
  {
    name: 'observed-scheduled',
    response: {
      accounting_state: 'valid',
      configured: true,
      scheduled_limit_bytes: 100,
      protection_limit_bytes: 200,
      scheduled_stored_bytes: 0,
      protection_stored_bytes: 0,
      scheduled_snapshot_count: 0,
      protection_snapshot_count: 0,
      scheduled_headroom_bytes: 100,
      protection_headroom_bytes: 200,
      capture_admission: 'observed_scheduled_limit',
      restore_admission: 'advisory_ready',
      observed_capture_pauses: {
        scheduled_limit_count: 1,
        protection_reserve_count: 0,
        latest_checked_at: '2026-01-01T00:00:00.000000Z',
      },
    },
  },
  {
    name: 'observed-scheduled-protection-now-full',
    response: {
      accounting_state: 'valid',
      configured: true,
      scheduled_limit_bytes: 100,
      protection_limit_bytes: 200,
      scheduled_stored_bytes: 0,
      protection_stored_bytes: 200,
      scheduled_snapshot_count: 0,
      protection_snapshot_count: 1,
      scheduled_headroom_bytes: 100,
      protection_headroom_bytes: 0,
      capture_admission: 'observed_scheduled_limit',
      restore_admission: 'protection_limit',
      observed_capture_pauses: {
        scheduled_limit_count: 1,
        protection_reserve_count: 0,
        latest_checked_at: '2026-01-01T00:00:00.000000Z',
      },
    },
  },
  {
    name: 'observed-scheduled-priority-over-reserve',
    response: {
      accounting_state: 'valid',
      configured: true,
      scheduled_limit_bytes: 100,
      protection_limit_bytes: 200,
      scheduled_stored_bytes: 0,
      protection_stored_bytes: 0,
      scheduled_snapshot_count: 0,
      protection_snapshot_count: 0,
      scheduled_headroom_bytes: 100,
      protection_headroom_bytes: 200,
      capture_admission: 'observed_scheduled_limit',
      restore_admission: 'advisory_ready',
      observed_capture_pauses: {
        scheduled_limit_count: 1,
        protection_reserve_count: 1,
        latest_checked_at: '2026-01-01T00:00:00.000000Z',
      },
    },
  },
  {
    name: 'unconfigured-with-stale-observed-counts',
    response: {
      accounting_state: 'valid',
      configured: false,
      scheduled_limit_bytes: null,
      protection_limit_bytes: null,
      scheduled_stored_bytes: 0,
      protection_stored_bytes: 0,
      scheduled_snapshot_count: 0,
      protection_snapshot_count: 0,
      scheduled_headroom_bytes: null,
      protection_headroom_bytes: null,
      capture_admission: 'unconfigured',
      restore_admission: 'unconfigured',
      observed_capture_pauses: {
        scheduled_limit_count: 1,
        protection_reserve_count: 1,
        latest_checked_at: '2026-01-01T00:00:00.000000Z',
      },
    },
  },
  {
    name: 'observed-reserve',
    response: {
      accounting_state: 'valid',
      configured: true,
      scheduled_limit_bytes: 100,
      protection_limit_bytes: 200,
      scheduled_stored_bytes: 0,
      protection_stored_bytes: 0,
      scheduled_snapshot_count: 0,
      protection_snapshot_count: 0,
      scheduled_headroom_bytes: 100,
      protection_headroom_bytes: 200,
      capture_admission: 'observed_protection_reserve',
      restore_admission: 'advisory_ready',
      observed_capture_pauses: {
        scheduled_limit_count: 0,
        protection_reserve_count: 1,
        latest_checked_at: '2026-01-01T00:00:00.000000Z',
      },
    },
  },
  {
    name: 'observed-reserve-now-zero-unused-reserve',
    response: {
      accounting_state: 'valid',
      configured: true,
      scheduled_limit_bytes: 100,
      protection_limit_bytes: 200,
      scheduled_stored_bytes: 0,
      protection_stored_bytes: 200,
      scheduled_snapshot_count: 0,
      protection_snapshot_count: 1,
      scheduled_headroom_bytes: 100,
      protection_headroom_bytes: 0,
      capture_admission: 'observed_protection_reserve',
      restore_admission: 'protection_limit',
      observed_capture_pauses: {
        scheduled_limit_count: 0,
        protection_reserve_count: 1,
        latest_checked_at: '2026-01-01T00:00:00.000000Z',
      },
    },
  },
  {
    name: 'observed-reserve-overridden-by-storage-unknown',
    response: {
      accounting_state: 'valid',
      configured: true,
      scheduled_limit_bytes: 100,
      protection_limit_bytes: 200,
      scheduled_stored_bytes: 0,
      protection_stored_bytes: 0,
      scheduled_snapshot_count: 0,
      protection_snapshot_count: 0,
      scheduled_headroom_bytes: 100,
      protection_headroom_bytes: 200,
      capture_admission: 'storage_unavailable',
      restore_admission: 'storage_unavailable',
      observed_capture_pauses: {
        scheduled_limit_count: 0,
        protection_reserve_count: 1,
        latest_checked_at: '2026-01-01T00:00:00.000000Z',
      },
    },
  },
  {
    name: 'observed-reserve-overridden-by-current-scheduled-limit',
    response: {
      accounting_state: 'valid',
      configured: true,
      scheduled_limit_bytes: 100,
      protection_limit_bytes: 200,
      scheduled_stored_bytes: 100,
      protection_stored_bytes: 0,
      scheduled_snapshot_count: 1,
      protection_snapshot_count: 0,
      scheduled_headroom_bytes: 0,
      protection_headroom_bytes: 200,
      capture_admission: 'scheduled_limit',
      restore_admission: 'advisory_ready',
      observed_capture_pauses: {
        scheduled_limit_count: 0,
        protection_reserve_count: 1,
        latest_checked_at: '2026-01-01T00:00:00.000000Z',
      },
    },
  },
  {
    name: 'observed-reserve-overridden-by-current-immediate-reserve',
    response: {
      accounting_state: 'valid',
      configured: true,
      scheduled_limit_bytes: 100,
      protection_limit_bytes: 200,
      scheduled_stored_bytes: 0,
      protection_stored_bytes: 0,
      scheduled_snapshot_count: 0,
      protection_snapshot_count: 0,
      scheduled_headroom_bytes: 100,
      protection_headroom_bytes: 200,
      capture_admission: 'protection_reserve',
      restore_admission: 'advisory_ready',
      observed_capture_pauses: {
        scheduled_limit_count: 0,
        protection_reserve_count: 1,
        latest_checked_at: '2026-01-01T00:00:00.000000Z',
      },
    },
  },
];

const pick = (overrides = {}) => ({ ...PRODUCER_POSITIVES[3].response, ...overrides });

describe('F7r3 返回字段内部一致性', () => {
  it('27 个真实生产者正例全部接受', () => {
    for (const { name, response } of PRODUCER_POSITIVES) {
      assert.equal(isSafetyView(response), true, name);
    }
  });

  it('已配置时的剩余必须精确等于 max(限额-用量,0)，不接受 0/0 的假确认', () => {
    const wrong = pick({ scheduled_headroom_bytes: 0, protection_headroom_bytes: 0 });
    assert.equal(isSafetyView(wrong), false);
    const body = { scheduled_limit_bytes: 100, protection_limit_bytes: 200, confirm_over_usage_pause: false };
    assert.equal(isOwnSafetyResult(wrong, body), false);
    // 精确剩余仍接受，且 own-result 只在其它条件也成立时为真。
    assert.equal(isSafetyView(pick()), true);
    assert.equal(isOwnSafetyResult(pick(), body), true);
    // 用量超过限额时剩余仍按 0 计算（与真实生产者一致）；越额必须带 scheduled_limit 标签。
    assert.equal(
      isSafetyView(
        pick({ scheduled_stored_bytes: 110, scheduled_headroom_bytes: 0, capture_admission: 'scheduled_limit' }),
      ),
      true,
    );
    assert.equal(
      isSafetyView(
        pick({ scheduled_stored_bytes: 110, scheduled_headroom_bytes: 10, capture_admission: 'scheduled_limit' }),
      ),
      false,
    );
    // 原始 ready 越额写法（未带上限标签）与生产者不一致，不能再接受。
    assert.equal(isSafetyView(pick({ scheduled_stored_bytes: 110, scheduled_headroom_bytes: 0 })), false);
  });

  it('configured=true 的保护限额 0 被拒绝（R1 回归）', () => {
    assert.equal(isSafetyView(pick({ protection_limit_bytes: 0, protection_headroom_bytes: 0 })), false);
    assert.equal(isSafetyView(pick({ scheduled_limit_bytes: 0, scheduled_headroom_bytes: 0 })), false);
    // 拒绝必须来自非正限额本身，而不是恰好同时出现的 ready 恢复代码。
    assert.equal(
      isSafetyView(
        pick({ protection_limit_bytes: 0, protection_headroom_bytes: 0, restore_admission: 'protection_limit' }),
      ),
      false,
    );
    assert.equal(
      isSafetyView(
        pick({ scheduled_limit_bytes: 0, scheduled_headroom_bytes: 0, capture_admission: 'scheduled_limit' }),
      ),
      false,
    );
  });

  it('T3 回归：保护限额 0 且其余配额代码一致时仍必须拒绝', () => {
    const t3 = pick({
      scheduled_limit_bytes: 100,
      protection_limit_bytes: 0,
      scheduled_stored_bytes: 0,
      protection_stored_bytes: 0,
      scheduled_snapshot_count: 0,
      protection_snapshot_count: 0,
      scheduled_headroom_bytes: 100,
      protection_headroom_bytes: 0,
      capture_admission: 'advisory_ready',
      restore_admission: 'protection_limit',
      observed_capture_pauses: { scheduled_limit_count: 0, protection_reserve_count: 0, latest_checked_at: null },
    });
    assert.equal(isSafetyView(t3), false);
  });

  it('未配置必须两个准入都为 unconfigured，混用被拒绝', () => {
    const base = {
      configured: false,
      scheduled_limit_bytes: null,
      protection_limit_bytes: null,
      scheduled_headroom_bytes: null,
      protection_headroom_bytes: null,
      capture_admission: 'unconfigured',
      restore_admission: 'unconfigured',
    };
    assert.equal(isSafetyView(pick(base)), true);
    assert.equal(isSafetyView(pick({ ...base, restore_admission: 'advisory_ready' })), false);
    assert.equal(isSafetyView(pick({ ...base, capture_admission: 'advisory_ready' })), false);
  });

  it('当前用量未达限额时不得声明 scheduled_limit / protection_limit', () => {
    assert.equal(isSafetyView(pick({ capture_admission: 'scheduled_limit' })), false);
    assert.equal(
      isSafetyView(
        pick({ scheduled_stored_bytes: 100, scheduled_headroom_bytes: 0, capture_admission: 'scheduled_limit' }),
      ),
      true,
    );
    assert.equal(isSafetyView(pick({ restore_admission: 'protection_limit' })), false);
    assert.equal(
      isSafetyView(
        pick({ protection_stored_bytes: 200, protection_headroom_bytes: 0, restore_admission: 'protection_limit' }),
      ),
      true,
    );
  });

  it('protection_reserve 需要当前未用预留>0（陈旧 observed 不改变当前预留判定）', () => {
    assert.equal(isSafetyView(pick({ capture_admission: 'protection_reserve' })), true);
    // 已用满保护预算 => 未用预留 0；不能标记即时 protection_reserve。
    assert.equal(
      isSafetyView(
        pick({ protection_stored_bytes: 200, protection_headroom_bytes: 0, capture_admission: 'protection_reserve' }),
      ),
      false,
    );
    // 但陈旧的 observed_protection_reserve 在当前未用预留为 0 时仍合法。
    assert.equal(
      isSafetyView(
        pick({
          protection_stored_bytes: 200,
          protection_headroom_bytes: 0,
          capture_admission: 'observed_protection_reserve',
          // protection full => restore must be protection_limit in the same sampled view.
          restore_admission: 'protection_limit',
          observed_capture_pauses: {
            scheduled_limit_count: 0,
            protection_reserve_count: 1,
            latest_checked_at: '2026-01-01T00:00:00.000000Z',
          },
        }),
      ),
      true,
    );
  });

  it('observed 代码与计数必须匹配且遵守优先级', () => {
    const withObserved = (capture, pauses) => pick({ capture_admission: capture, observed_capture_pauses: pauses });
    const none = { scheduled_limit_count: 0, protection_reserve_count: 0, latest_checked_at: null };
    const sched = { scheduled_limit_count: 1, protection_reserve_count: 0, latest_checked_at: null };
    const reserve = { scheduled_limit_count: 0, protection_reserve_count: 1, latest_checked_at: null };
    assert.equal(isSafetyView(withObserved('observed_scheduled_limit', sched)), true);
    assert.equal(isSafetyView(withObserved('observed_scheduled_limit', none)), false);
    assert.equal(isSafetyView(withObserved('observed_protection_reserve', reserve)), true);
    assert.equal(isSafetyView(withObserved('observed_protection_reserve', sched)), false);
    assert.equal(isSafetyView(withObserved('advisory_ready', sched)), false);
    assert.equal(isSafetyView(withObserved('advisory_ready', reserve)), false);
    // 当前限额优先：已满时不能仍是 observed/advisory_ready。
    assert.equal(
      isSafetyView(
        pick({
          scheduled_stored_bytes: 100,
          scheduled_headroom_bytes: 0,
          capture_admission: 'observed_scheduled_limit',
          observed_capture_pauses: sched,
        }),
      ),
      false,
    );
  });

  it('准入对组合必须来自同一份一致视图', () => {
    const pair = (capture, restore, overrides = {}) =>
      isSafetyView(pick({ capture_admission: capture, restore_admission: restore, ...overrides }));
    assert.equal(pair('protection_reserve', 'advisory_ready'), true);
    assert.equal(pair('protection_reserve', 'protection_limit'), false);
    assert.equal(pair('protection_reserve', 'storage_floor'), false);
    assert.equal(
      pair('scheduled_limit', 'storage_floor', { scheduled_stored_bytes: 100, scheduled_headroom_bytes: 0 }),
      true,
    );
    assert.equal(pair('storage_floor', 'storage_unavailable', { capture_admission: 'storage_floor' }), false);
    assert.equal(pair('storage_unavailable', 'storage_unavailable'), true);
    // restore=protection_limit requires protection full in the same view (oracle protection-full-ready-capture).
    assert.equal(pair('advisory_ready', 'protection_limit'), false);
    assert.equal(
      pair('advisory_ready', 'protection_limit', { protection_stored_bytes: 200, protection_headroom_bytes: 0 }),
      true,
    );
    // Protection full: capture stays admissible, but restore must be protection_limit in the same
    // sampled view; advisory_ready+advisory_ready with P>=R is incoherent (oracle case
    // protection-full-ready-capture is capture=advisory_ready + restore=protection_limit).
    assert.equal(
      pair('advisory_ready', 'advisory_ready', { protection_stored_bytes: 200, protection_headroom_bytes: 0 }),
      false,
    );
  });
});

describe('F7r3 覆盖每个有限分支', () => {
  const body = { scheduled_limit_bytes: 100, protection_limit_bytes: 200, confirm_over_usage_pause: false };

  it('未配置时任一准入不是 unconfigured 都被拒绝（两向）', () => {
    const base = {
      ...PRODUCER_POSITIVES[1].response,
    };
    assert.equal(isSafetyView(base), true);
    assert.equal(isSafetyView({ ...base, capture_admission: 'scheduled_limit' }), false);
    assert.equal(isSafetyView({ ...base, restore_admission: 'protection_limit' }), false);
  });

  it('准入为 accounting_unavailable 的有效核算视图被拒绝', () => {
    assert.equal(isSafetyView(pick({ capture_admission: 'accounting_unavailable' })), false);
    assert.equal(isSafetyView(pick({ restore_admission: 'accounting_unavailable' })), false);
  });

  it('不可用视图的每个 NULL 字段和准入都必须一致', () => {
    const unavailable = PRODUCER_POSITIVES[0].response;
    assert.equal(isSafetyView(unavailable), true);
    for (const name of [
      'scheduled_limit_bytes',
      'protection_limit_bytes',
      'scheduled_stored_bytes',
      'protection_stored_bytes',
      'scheduled_snapshot_count',
      'protection_snapshot_count',
      'scheduled_headroom_bytes',
      'protection_headroom_bytes',
    ]) {
      assert.equal(isSafetyView({ ...unavailable, [name]: 0 }), false, name);
    }
    assert.equal(isSafetyView({ ...unavailable, capture_admission: 'advisory_ready' }), false);
    assert.equal(isSafetyView({ ...unavailable, restore_admission: 'advisory_ready' }), false);
  });

  it('非法类型与未知代码在闭集边界被拒绝', () => {
    assert.equal(isSafetyView(null), false);
    assert.equal(isSafetyView(7), false);
    assert.equal(isSafetyView(pick({ accounting_state: 'mystery' })), false);
    assert.equal(isSafetyView(pick({ configured: 'yes' })), false);
    assert.equal(isSafetyView(pick({ capture_admission: 'mystery' })), false);
    assert.equal(isSafetyView(pick({ restore_admission: 'mystery' })), false);
    assert.equal(isSafetyView(pick({ scheduled_stored_bytes: -1 })), false);
    assert.equal(isSafetyView(pick({ protection_snapshot_count: 1.5 })), false);
    assert.equal(isSafetyView(pick({ observed_capture_pauses: null })), false);
    assert.equal(
      isSafetyView(
        pick({
          observed_capture_pauses: { scheduled_limit_count: -1, protection_reserve_count: 0, latest_checked_at: null },
        }),
      ),
      false,
    );
    assert.equal(
      isSafetyView(
        pick({
          observed_capture_pauses: { scheduled_limit_count: 0, protection_reserve_count: 0, latest_checked_at: 5 },
        }),
      ),
      false,
    );
  });

  it('每个恢复标签配对都在正确捕获标签下成立/失败', () => {
    const at = (capture, restore, o = {}) =>
      isSafetyView(pick({ capture_admission: capture, restore_admission: restore, ...o }));
    const schedFull = { scheduled_stored_bytes: 100, scheduled_headroom_bytes: 0 };
    const protFull = { protection_stored_bytes: 200, protection_headroom_bytes: 0 };
    // scheduled_limit accepts advisory/protection/[storage_*]
    assert.equal(at('scheduled_limit', 'advisory_ready', schedFull), true);
    assert.equal(at('scheduled_limit', 'protection_limit', { ...schedFull, ...protFull }), true);
    assert.equal(at('scheduled_limit', 'storage_unavailable', schedFull), true);
    assert.equal(at('scheduled_limit', 'storage_floor', schedFull), true);
    // storage_floor only pairs storage_floor/protection_limit
    assert.equal(at('storage_floor', 'storage_floor'), true);
    assert.equal(at('storage_floor', 'storage_unavailable'), false);
    assert.equal(at('storage_floor', 'advisory_ready'), false);
    assert.equal(at('storage_floor', 'protection_limit', protFull), true);
    // storage_unavailable only pairs storage_unavailable/protection_limit
    assert.equal(at('storage_unavailable', 'storage_unavailable'), true);
    assert.equal(at('storage_unavailable', 'storage_floor'), false);
    assert.equal(at('storage_unavailable', 'advisory_ready'), false);
    assert.equal(at('storage_unavailable', 'protection_limit', protFull), true);
    // observed_scheduled pairs advisory/protection
    const obsSched = {
      observed_capture_pauses: { scheduled_limit_count: 1, protection_reserve_count: 0, latest_checked_at: null },
    };
    assert.equal(at('observed_scheduled_limit', 'advisory_ready', obsSched), true);
    assert.equal(at('observed_scheduled_limit', 'storage_floor', obsSched), false);
    // protection_reserve only pairs advisory_ready
    assert.equal(at('protection_reserve', 'storage_unavailable'), false);
  });

  it('当前满额保护预算禁止只用保护标签以外的非保护恢复', () => {
    const protFull = { protection_stored_bytes: 200, protection_headroom_bytes: 0 };
    assert.equal(
      isSafetyView(pick({ ...protFull, capture_admission: 'advisory_ready', restore_admission: 'advisory_ready' })),
      false,
    );
    assert.equal(
      isSafetyView(pick({ ...protFull, capture_admission: 'advisory_ready', restore_admission: 'protection_limit' })),
      true,
    );
    // optional chaining/format helpers do not regress on the observed summary text.
    const lines = describeSafetyFacts(
      pick({
        capture_admission: 'observed_scheduled_limit',
        observed_capture_pauses: {
          scheduled_limit_count: 1,
          protection_reserve_count: 0,
          latest_checked_at: '2026-01-01T00:00:00.000000Z',
        },
      }),
    );
    assert.ok(lines.some((line) => line.includes('最近检查因预算暂停')));
  });

  it('own-save 确认仅在 isSafetyView 成立时可能为真', () => {
    assert.equal(isOwnSafetyResult(pick({ restore_admission: 'storage_floor' }), body), false);
    assert.equal(isOwnSafetyResult(pick(), body), true);
    assert.equal(isOwnSafetyResult(pick({ scheduled_limit_bytes: 101 }), body), false);
  });
});

describe('F7r4 配额等价双向与正限额边界', () => {
  it('scheduled_limit 当且仅当定时用量达到限额（等号即满，存储/预留/ready 不能替代）', () => {
    // 合法对照：未达限额时 ready 仍成立。
    assert.equal(isSafetyView(pick()), true);
    // 等号边界与越额：带当前限额标签才成立。
    assert.equal(
      isSafetyView(
        pick({ scheduled_stored_bytes: 100, scheduled_headroom_bytes: 0, capture_admission: 'scheduled_limit' }),
      ),
      true,
    );
    assert.equal(
      isSafetyView(
        pick({ scheduled_stored_bytes: 110, scheduled_headroom_bytes: 0, capture_admission: 'scheduled_limit' }),
      ),
      true,
    );
    // 达到限额时缺少当前限额标签（ready）必须拒绝。
    assert.equal(isSafetyView(pick({ scheduled_stored_bytes: 100, scheduled_headroom_bytes: 0 })), false);
    assert.equal(isSafetyView(pick({ scheduled_stored_bytes: 110, scheduled_headroom_bytes: 0 })), false);
    // 达到限额时存储类或预留标签也不能替代当前限额优先级。
    assert.equal(
      isSafetyView(
        pick({
          scheduled_stored_bytes: 100,
          scheduled_headroom_bytes: 0,
          capture_admission: 'storage_floor',
          restore_admission: 'storage_floor',
        }),
      ),
      false,
    );
    assert.equal(
      isSafetyView(
        pick({
          scheduled_stored_bytes: 100,
          scheduled_headroom_bytes: 0,
          capture_admission: 'storage_unavailable',
          restore_admission: 'storage_unavailable',
        }),
      ),
      false,
    );
    assert.equal(
      isSafetyView(
        pick({ scheduled_stored_bytes: 100, scheduled_headroom_bytes: 0, capture_admission: 'protection_reserve' }),
      ),
      false,
    );
  });

  it('protection_limit 当且仅当保护用量达到限额（等号即满，存储/ready 不能替代）', () => {
    // 合法对照：未达限额时 ready 与保护预算保留均成立。
    assert.equal(isSafetyView(pick()), true);
    assert.equal(isSafetyView(pick({ capture_admission: 'protection_reserve' })), true);
    // 等号边界与越额：带当前限额标签才成立。
    assert.equal(
      isSafetyView(
        pick({ protection_stored_bytes: 200, protection_headroom_bytes: 0, restore_admission: 'protection_limit' }),
      ),
      true,
    );
    assert.equal(
      isSafetyView(
        pick({ protection_stored_bytes: 210, protection_headroom_bytes: 0, restore_admission: 'protection_limit' }),
      ),
      true,
    );
    // 达到限额时缺少当前限额标签（ready）必须拒绝。
    assert.equal(isSafetyView(pick({ protection_stored_bytes: 200, protection_headroom_bytes: 0 })), false);
    assert.equal(isSafetyView(pick({ protection_stored_bytes: 210, protection_headroom_bytes: 0 })), false);
    // 达到限额时存储类标签不能替代当前限额优先级。
    assert.equal(
      isSafetyView(
        pick({
          protection_stored_bytes: 200,
          protection_headroom_bytes: 0,
          capture_admission: 'storage_floor',
          restore_admission: 'storage_floor',
        }),
      ),
      false,
    );
    assert.equal(
      isSafetyView(
        pick({
          protection_stored_bytes: 200,
          protection_headroom_bytes: 0,
          capture_admission: 'storage_unavailable',
          restore_admission: 'storage_unavailable',
        }),
      ),
      false,
    );
  });
});
