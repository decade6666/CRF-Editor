import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import * as backup from '../src/composables/useSystemBackups.js';

const currentDir = path.dirname(fileURLToPath(import.meta.url));
const read = (relative) => {
  try {
    return readFileSync(path.resolve(currentDir, relative), 'utf8');
  } catch {
    return '';
  }
};
const panelSource = read('../src/components/SystemBackupsPanel.vue');
const hostSource = read('../src/components/DesignBaselinesView.vue');
const composableSource = read('../src/composables/useSystemBackups.js');
const apiSource = read('../src/composables/useApi.js');

const HEX32 = 'a'.repeat(32);
const HEX64 = 'c'.repeat(64);
const REQUEST = 'b'.repeat(32);

function policy(overrides = {}) {
  return {
    schedule: { enabled: true, time: '02:00' },
    age: { enabled: true, days: 30 },
    size: { enabled: false, bytes: null },
    ...overrides,
  };
}

function run(overrides = {}) {
  return {
    id: HEX32,
    origin: 'manual',
    status: 'complete',
    created_at: '2026-12-13T01:00:00Z',
    capture_started_at: '2026-12-13T01:00:01Z',
    capture_completed_at: '2026-12-13T01:00:10Z',
    completed_at: '2026-12-13T01:00:20Z',
    set_id: HEX32,
    progress: { projects_done: 3, projects_total: 3 },
    error: null,
    warnings: [],
    ...overrides,
  };
}

function status(overrides = {}) {
  return {
    available: true,
    busy: false,
    active_run: null,
    next_due: { local_date: '2026-12-14', time: '02:00', zone: 'CST', offset_minutes: 480 },
    observed_zone: 'CST',
    offset_minutes: 480,
    clock_warning: null,
    last_outcome: run(),
    storage: {
      free_bytes: 1024,
      same_device: true,
      c6_reserve_bytes: 0,
      retained_bytes: 10,
      manual_bytes: 2,
      protection_bytes: 1,
      staging_bytes: 0,
      transport_bytes: 0,
      residual_bytes: 0,
    },
    warnings: [],
    ...overrides,
  };
}

function setSummary(overrides = {}) {
  return {
    id: HEX32,
    run_id: HEX32,
    origin: 'scheduled',
    captured_at: '2026-12-13T01:00:00Z',
    completed_at: '2026-12-13T01:00:20Z',
    byte_count: 100,
    project_count: 2,
    active_project_count: 2,
    manifest_sha256: HEX64,
    usable: true,
    protected_reasons: [],
    cleanup_complete: true,
    ...overrides,
  };
}

function record(overrides = {}) {
  return {
    id: HEX32,
    label: '正式版本',
    created_at: '2026-12-13T01:00:00Z',
    content_hash: HEX64,
    kind: 'formal_pair',
    origin: 'manual',
    storage_source: 'full_set',
    capabilities: {},
    layout_hash: HEX64,
    layout_mode: 'server_automatic',
    asset_hash: null,
    artifacts: [
      { kind: 'ecrf', byte_count: 8, sha256: HEX64 },
      { kind: 'acrf', byte_count: 8, sha256: HEX64 },
    ],
    ...overrides,
  };
}

function cleanupPreview(overrides = {}) {
  return {
    preview_id: HEX32,
    preview_hash: HEX64,
    expires_at: '2026-12-13T01:10:00Z',
    catalog_generation: 4,
    eligible: [{ id: HEX32, byte_count: 100 }],
    protected: [{ id: 'd'.repeat(32), reasons: ['latest_good'] }],
    eligible_bytes: 100,
    projected_retained_bytes: 50,
    warnings: [],
    ...overrides,
  };
}

describe('system backup frozen HTTP contract constants', () => {
  it('pins the frozen prefix, page size and transport cap', () => {
    assert.equal(backup.SYSTEM_BACKUPS_BASE, '/api/admin/system-backups');
    assert.equal(backup.SYSTEM_BACKUP_PAGE_SIZE, 20);
    assert.equal(backup.SYSTEM_BACKUP_DOWNLOAD_CAP, 16 * 1024 ** 3 + 128 * 1024 ** 2);
  });

  it('run and origin labels are immutable and cover the frozen code sets', () => {
    assert.ok(Object.isFrozen(backup.RUN_STATUS_LABELS));
    assert.ok(Object.isFrozen(backup.RUN_ORIGIN_LABELS));
    for (const code of [
      'accepted',
      'capturing',
      'rendering',
      'verifying',
      'publishing',
      'complete',
      'failed',
      'interrupted',
      'cancelled',
    ]) {
      assert.equal(typeof backup.RUN_STATUS_LABELS[code], 'string');
    }
    assert.deepEqual(Object.keys(backup.RUN_ORIGIN_LABELS).sort(), ['manual', 'scheduled']);
  });

  it('mints lower-hex32 manual request identities', () => {
    const id = backup.newBackupRequestId();
    assert.match(id, /^[0-9a-f]{32}$/);
    assert.notEqual(backup.newBackupRequestId(), id);
  });
});

describe('system backup contract validators', () => {
  it('accepts the frozen policy and rejects time/positive violations', () => {
    assert.equal(backup.isPolicyBody(policy()), true);
    assert.equal(backup.isPolicyBody(policy({ size: { enabled: true, bytes: 10 } })), true);
    assert.equal(backup.isPolicyBody(policy({ schedule: { enabled: true, time: '24:00' } })), false);
    assert.equal(backup.isPolicyBody(policy({ age: { enabled: true, days: 0 } })), false);
    assert.equal(backup.isPolicyBody(policy({ size: { enabled: true, bytes: null } })), false);
    assert.equal(backup.isPolicyBody(policy({ size: { enabled: false, bytes: -1 } })), false);
  });

  it('accepts fresh policy generation zero and positive safe integers without coercion', () => {
    // Fresh persisted policies start at zero; rejecting zero was the frontend defect.
    for (const generation of [0, 1, 2, Number.MAX_SAFE_INTEGER]) {
      assert.equal(backup.isPolicyResponse({ generation, policy: policy() }), true, `generation ${generation}`);
    }
  });

  it('rejects invalid or missing policy generations without loosening policy validation', () => {
    const invalid = [-1, 0.5, Number.MAX_SAFE_INTEGER + 1, '0', '1', null, true, false, undefined, NaN, Infinity];
    for (const generation of invalid) {
      assert.equal(backup.isPolicyResponse({ generation, policy: policy() }), false, `generation ${String(generation)}`);
    }
    assert.equal(backup.isPolicyResponse({ policy: policy() }), false);
    assert.equal(backup.isPolicyResponse({ generation: 0 }), false);
    assert.equal(backup.isPolicyResponse({ generation: 0, policy: null }), false);
    assert.equal(backup.isPolicyResponse({ generation: 0, policy: policy({ age: { enabled: true, days: 0 } }) }), false);
    assert.equal(backup.isPolicyResponse({ generation: 0, policy: policy({ size: { enabled: true, bytes: 0 } }) }), false);
  });

  it('accepts complete status and rejects unknown treated as measured zero', () => {
    assert.equal(backup.isStatusResponse(status()), true);
    assert.equal(backup.isStatusResponse(status({ storage: { ...status().storage, free_bytes: null } })), true);
    assert.equal(backup.isStatusResponse(status({ clock_warning: 'clock held' })), true);
    assert.equal(backup.isStatusResponse(status({ storage: { ...status().storage, retained_bytes: null } })), false);
    assert.equal(backup.isStatusResponse(status({ available: 'yes' })), false);
    assert.equal(backup.isStatusResponse({ ...status(), storage: undefined }), false);
  });

  it('validates run records, pages and run results', () => {
    assert.equal(backup.isRunRecord(run()), true);
    assert.equal(backup.isRunRecord(run({ status: 'unknown' })), false);
    assert.equal(backup.isRunRecord(run({ progress: { projects_done: 0, projects_total: null } })), true);
    assert.equal(backup.isRunResult({ run_id: HEX32, status: 'accepted' }), true);
    assert.equal(backup.isRunResult({ run_id: HEX32, status: 'made-up' }), false);
    const page = { items: [run()], total: 1, page: 1, limit: 20 };
    assert.equal(backup.isPaged(page, backup.isRunRecord), true);
    assert.equal(backup.isPaged({ ...page, page: 0 }, backup.isRunRecord), false);
  });

  it('validates set summaries, project pages and record pages', () => {
    assert.equal(backup.isSetSummary(setSummary()), true);
    assert.equal(backup.isSetSummary(setSummary({ manifest_sha256: 'bad' })), false);
    assert.equal(backup.isSetPage({ items: [setSummary()], total: 1, page: 1, limit: 20 }), true);
    const project = { project_id: 7, name: '项目', deleted: false, incarnation: HEX32, records_count: 2 };
    assert.equal(backup.isProjectPage({ items: [project], total: 1, page: 1, limit: 20 }), true);
    assert.equal(
      backup.isProjectPage({ items: [{ ...project, project_id: 0 }], total: 1, page: 1, limit: 20 }),
      false,
    );
    assert.equal(backup.isHistoryRecordInfo(record()), true);
    assert.equal(backup.isRecordPage({ items: [record()], total: 1, page: 1, limit: 20 }), true);
    assert.equal(backup.isRecordPage({ items: [{ ...record(), kind: 'live' }], total: 1, page: 1, limit: 20 }), false);
  });

  it('validates the record detail binding and refuses mismatched identity', () => {
    const detail = {
      set_id: HEX32,
      project_id: 7,
      project_incarnation: HEX32,
      record: record(),
      snapshot: { schema_version: 1 },
      column_widths: {},
    };
    assert.equal(backup.isRecordDetail(detail), true);
    assert.equal(backup.isRecordDetail({ ...detail, set_id: 'bad' }), false);
  });

  it('requires strict lowercase hex32 incarnation identity for project and record detail (no coercion)', () => {
    const project = { project_id: 7, name: '项目', deleted: false, incarnation: HEX32, records_count: 2 };
    const detail = {
      set_id: HEX32,
      project_id: 7,
      project_incarnation: HEX32,
      record: record(),
      snapshot: {},
      column_widths: {},
    };
    assert.equal(backup.isSetProject(project), true);
    assert.equal(backup.isRecordDetail(detail), true);
    // integer count, uppercase, short, long, whitespace, empty and null must all be rejected as identity.
    const invalid = [1, 0, 'A'.repeat(32), 'a'.repeat(31), 'a'.repeat(33), ` ${'a'.repeat(31)}`, 'a'.repeat(32) + ' ', '', null];
    for (const bad of invalid) {
      assert.equal(backup.isSetProject({ ...project, incarnation: bad }), false, `incarnation ${JSON.stringify(bad)}`);
      assert.equal(
        backup.isRecordDetail({ ...detail, project_incarnation: bad }),
        false,
        `project_incarnation ${JSON.stringify(bad)}`,
      );
    }
    const { incarnation: _incarnation, ...projectWithoutIncarnation } = project;
    const { project_incarnation: _projectIncarnation, ...detailWithoutIncarnation } = detail;
    assert.equal(backup.isSetProject(projectWithoutIncarnation), false);
    assert.equal(backup.isRecordDetail(detailWithoutIncarnation), false);
  });

  it('validates cleanup previews, policy previews and cleanup results', () => {
    assert.equal(backup.isCleanupPreview(cleanupPreview()), true);
    assert.equal(backup.isCleanupPreview(cleanupPreview({ eligible: [{ id: 'x', byte_count: 1 }] })), false);
    const policyPreview = {
      preview_id: HEX32,
      preview_hash: HEX64,
      expires_at: '2026-12-13T01:10:00Z',
      current_generation: 2,
      policy: policy(),
      cleanup: { eligible: 1, protected: 1, eligible_bytes: 10, projected_retained_bytes: 5, warnings: [] },
    };
    assert.equal(backup.isPolicyPreview(policyPreview), true);
    assert.equal(
      backup.isPolicyPreview({ ...policyPreview, cleanup: { ...policyPreview.cleanup, eligible: -1 } }),
      false,
    );
    const result = { cleanup_complete: true, removed_ids: [HEX32], residual_bytes: 0, warnings: [] };
    assert.equal(backup.isCleanupResult(result), true);
    assert.equal(backup.isCleanupResult({ ...result, removed_ids: ['x'] }), false);
  });

  it('classifies access loss versus definite refusal without masking unknown outcomes', () => {
    assert.equal(backup.isAccessLoss({ status: 401 }), true);
    assert.equal(backup.isAccessLoss({ status: 403 }), true);
    assert.equal(backup.isAccessLoss({ status: 500 }), false);
    assert.equal(backup.isDefiniteRefusal({ status: 409 }), true);
    assert.equal(backup.isDefiniteRefusal({ status: 500 }), false);
    assert.equal(backup.isDefiniteRefusal({ status: undefined }), false);
  });

  it('builds the closed policy request body and rejects invalid input', () => {
    const good = backup.policyRequestBodyFrom({
      scheduleEnabled: true,
      scheduleTime: '03:30',
      ageEnabled: true,
      ageDays: '30',
      sizeEnabled: false,
      sizeBytes: '',
    });
    assert.deepEqual(good.body, policy({ schedule: { enabled: true, time: '03:30' } }));
    assert.deepEqual(good.errors, []);
    const bad = backup.policyRequestBodyFrom({
      scheduleEnabled: true,
      scheduleTime: '25:00',
      ageEnabled: true,
      ageDays: '0',
      sizeEnabled: true,
      sizeBytes: '',
    });
    assert.equal(bad.body, null);
    assert.ok(bad.errors.length >= 2);
  });

  it('detects supported writable-sink capability and never claims unsupported', () => {
    assert.equal(backup.supportsSystemBackupDownload({ showSaveFilePicker: () => {} }), true);
    assert.equal(backup.supportsSystemBackupDownload({}), false);
    assert.equal(backup.supportsSystemBackupDownload(undefined), false);
  });
});

describe('system backup frozen route and transport wiring', () => {
  it('composable uses every frozen route literal through api (no bare fetch)', () => {
    for (const fragment of [
      '/policy',
      '/status',
      '/runs',
      '/runs/by-request/',
      '/sets',
      '/projects',
      '/records',
      '/originals/',
      '/comparison',
      '/comparison/report',
      '/cleanup/preview',
      '/cleanup',
      '/delete/preview',
      '/download',
    ]) {
      assert.ok(composableSource.includes(fragment), `missing frozen route fragment ${fragment}`);
    }
    assert.doesNotMatch(composableSource, /\bfetch\s*\(/, 'composable must go through useApi, not bare fetch');
    assert.match(composableSource, /api\.get\(/);
    assert.match(composableSource, /api\.post\(/);
    assert.match(composableSource, /api\.put\(/);
    assert.match(composableSource, /api\.del\(/);
    assert.match(composableSource, /api\.getOriginal\(/);
    assert.match(composableSource, /api\.downloadSystemBackup\(/);
  });

  it('panel renders one global section without unsafe HTML or native fetch', () => {
    assert.doesNotMatch(panelSource, /v-html/);
    assert.doesNotMatch(panelSource, /\bfetch\s*\(/);
    assert.match(panelSource, /aria-/);
    assert.match(panelSource, /useSystemBackups/);
  });

  it('host renders the global panel once with active and access-lost wiring, independent of project', () => {
    assert.match(hostSource, /import SystemBackupsPanel from '\.\/SystemBackupsPanel\.vue'/);
    const occurrences = [...hostSource.matchAll(/<SystemBackupsPanel\b/g)].length;
    assert.equal(occurrences, 1, 'SystemBackupsPanel must render exactly once');
    const call = hostSource.match(/<SystemBackupsPanel([\s\S]*?)\/>/)?.[1] ?? '';
    assert.match(call, /:active="active"/);
    assert.match(call, /@access-lost=/);
    assert.doesNotMatch(call, /v-if="projectId"/, 'panel must be independent of a selected live project');
  });

  it('useApi exposes exactly one additive streaming method and keeps the 64MiB original method intact', () => {
    assert.match(apiSource, /downloadSystemBackup/);
    assert.match(apiSource, /X-CRF-Original-SHA256/);
    assert.match(apiSource, /64 \* 1024 \* 1024/);
    const streaming = apiSource.match(/async function _downloadSystemBackup[\s\S]*?\n}\n/)?.[0] ?? '';
    assert.ok(streaming, 'streaming helper must exist');
    assert.doesNotMatch(streaming, /\.blob\(\)/);
    assert.doesNotMatch(streaming, /arrayBuffer\(\)/);
    assert.match(streaming, /getReader\(\)/);
    assert.match(streaming, /writable\.write\(/);
    assert.match(streaming, /writable\.close\(/);
    assert.doesNotMatch(streaming, /[?&]token=/);
  });
});
