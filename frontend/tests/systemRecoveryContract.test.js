// C8 回档面板与服务器的约定：原因代码、阶段名称和数量上限必须一致，避免一端改动后界面只显示“不可用”。
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  RECOVERY_PHASE_LABELS,
  RECOVERY_REASON_TEXT,
  RECOVERY_SET_LIMIT,
  isRecoveryRefusal,
} from '../src/composables/useSystemRecovery.js';

const backend = (path) => readFileSync(new URL(`../../backend/src/${path}`, import.meta.url), 'utf8');
const router = backend('routers/system_recovery.py');

test('每个阶段都有对应说明，且没有多余阶段', () => {
  const block = /REQUEST_PHASES = \(([^)]*)\)/.exec(backend('services/system_recovery_types.py'))[1];
  const phases = [...block.matchAll(/"([a-z_]+)"/g)].map((match) => match[1]);
  assert.equal(phases.length, 13);
  assert.deepEqual(Object.keys(RECOVERY_PHASE_LABELS).sort(), phases.sort());
});

test('接口给出的每个不可用原因都有对应说明', () => {
  const session = /def _session_reason[\s\S]*?\n\n\n/.exec(router)[0];
  const capability = /def get_capability[\s\S]*?\n\n\n/.exec(router)[0];
  const unavailable = /NORMAL_UNAVAILABLE_REASONS = frozenset\(\s*\{([^}]*)\}/.exec(
    backend('services/system_recovery_bootstrap.py'),
  )[1];
  const codes = [
    ...[...session.matchAll(/return "([a-z_]+)"/g)].map((match) => match[1]),
    ...[...capability.matchAll(/reason = (.*)/g)].flatMap(([, line]) =>
      [...line.matchAll(/"([a-z_]+)"/g)].map((match) => match[1]),
    ),
    ...[...unavailable.matchAll(/"([a-z_]+)"/g)].map((match) => match[1]),
  ];
  assert.ok(codes.length >= 11, codes.join());
  assert.deepEqual([...new Set(codes)].sort(), Object.keys(RECOVERY_REASON_TEXT).sort());
});

test('预览响应提供剩余有效秒数和影响中的最低可用空间', () => {
  const preview = /def preview\([\s\S]*?\n\n\n/.exec(router)[0];
  assert.match(preview, /^ {8}"expires_in_seconds": expires_in_seconds,/m);
  const impact = /"impact": \{([\s\S]*?)\}/.exec(preview)[1];
  assert.match(impact, /"required_bytes": created\.space\.required_bytes,/);
});

test('列表数量不超过服务器单页上限', () => {
  const limit = Number(/MAX_PAGE_LIMIT = (\d+)/.exec(backend('routers/system_backups.py'))[1]);
  assert.ok(RECOVERY_SET_LIMIT <= limit);
});

test('结果未知的代码不能当作明确拒绝', () => {
  const errors = backend('services/system_recovery_errors.py');
  assert.match(errors, /SYSTEM_RECOVERY_OUTCOME_UNKNOWN, detail, 500\)/);
  assert.equal(isRecoveryRefusal({ code: 'SYSTEM_RECOVERY_OUTCOME_UNKNOWN', status: 500 }), false);
  assert.equal(isRecoveryRefusal({ code: 'SYSTEM_RECOVERY_BUSY', status: 409 }), true);
});

// 拒绝后按“回档没有开始”处理依赖：查询未知请求时，服务器返回 404 + SYSTEM_RECOVERY_NOT_FOUND。
test('未知请求的 404 拒绝代码与服务器一致', () => {
  const errors = backend('services/system_recovery_errors.py');
  assert.match(errors, /^SYSTEM_RECOVERY_NOT_FOUND = "SYSTEM_RECOVERY_NOT_FOUND"$/m);
  assert.match(errors, /return SystemRecoveryError\(SYSTEM_RECOVERY_NOT_FOUND, detail, 404\)/);
  assert.match(backend('services/system_recovery_control.py'), /def _request_row[\s\S]*?raise _not_found\(\)/);
  assert.equal(isRecoveryRefusal({ code: 'SYSTEM_RECOVERY_NOT_FOUND', status: 404 }), true);
});
