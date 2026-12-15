// C7 integration at node:test level: real frontend composable + real useApi transport
// driven over synthetic HTTP responses matching the frozen D wire schema.
// This is not a live backend process, a real browser, or a file-picker acceptance run.
import { afterEach, beforeEach, describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { effectScope, ref } from 'vue';
import { ElMessage, ElMessageBox } from 'element-plus';
import * as backup from '../src/composables/useSystemBackups.js';
import { api } from '../src/composables/useApi.js';

const SET_ID = '11111111111111111111111111111111';
const RUN_ID = '22222222222222222222222222222222';
const RECORD_ID = '33333333333333333333333333333333';
const REQUEST_ID = '44444444444444444444444444444444';
const INCARNATION = '774a2066a55a1cf62b4e9bb94926424a';
const HEX64 = 'a'.repeat(64);
const TOKEN = 'synthetic-test-token-f';

const originalFetch = globalThis.fetch;
const originalStorage = globalThis.localStorage;
const originalWindow = globalThis.window;
const originalDocument = globalThis.document;
const originalCreateObjectURL = URL.createObjectURL;
const originalRevokeObjectURL = URL.revokeObjectURL;

let storage;
let windowEvents;
let fetchCalls;
let routes;
let confirmResult;
let messages;

function defaultPolicy(overrides = {}) {
  return {
    schedule: { enabled: true, time: '02:00' },
    age: { enabled: true, days: 30 },
    size: { enabled: false, bytes: null },
    ...overrides,
  };
}

function setSummary(overrides = {}) {
  return {
    id: SET_ID,
    run_id: RUN_ID,
    origin: 'scheduled',
    captured_at: '2026-12-15T03:09:18Z',
    completed_at: '2026-12-15T03:09:25Z',
    byte_count: 642337,
    project_count: 4,
    active_project_count: 3,
    manifest_sha256: HEX64,
    usable: true,
    protected_reasons: ['最近可用备份'],
    cleanup_complete: true,
    ...overrides,
  };
}

function recordInfo(overrides = {}) {
  return {
    id: RECORD_ID,
    label: '已有留档1',
    created_at: '2026-11-01 00:00:00.000000',
    content_hash: HEX64,
    kind: 'formal_pair',
    origin: 'manual',
    storage_source: 'full_set',
    capabilities: { schema_version: 1, kind: 'formal_pair', origin: 'manual', storage_source: 'full_set' },
    layout_hash: HEX64,
    layout_mode: 'server_automatic',
    asset_hash: null,
    artifacts: [
      { kind: 'ecrf', byte_count: 4, sha256: 'b'.repeat(64) },
      { kind: 'acrf', byte_count: 4, sha256: 'c'.repeat(64) },
    ],
    ...overrides,
  };
}

function statusPayload(overrides = {}) {
  return {
    available: true,
    busy: false,
    active_run: null,
    next_due: { local_date: '2026-12-16', time: '02:00', zone: 'CST', offset_minutes: 480 },
    observed_zone: 'CST',
    offset_minutes: 480,
    clock_warning: null,
    last_outcome: null,
    storage: {
      free_bytes: 1048576,
      same_device: true,
      c6_reserve_bytes: 0,
      retained_bytes: 642337,
      manual_bytes: 0,
      protection_bytes: 642337,
      staging_bytes: 0,
      transport_bytes: 0,
      residual_bytes: 0,
    },
    warnings: [],
    ...overrides,
  };
}

function json(data, status = 200) {
  return new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } });
}

function urlOf(input) {
  return typeof input === 'string' ? input : input.url;
}

function routeFetch(table = {}) {
  globalThis.fetch = async (input, options = {}) => {
    const url = urlOf(input);
    const method = options.method || 'GET';
    fetchCalls.push({ url, method, options });
    const key = `${method} ${url}`;
    const handler = table[key] ?? table[url] ?? table[`${method}:${url.replace(/^\/api\/admin\/system-backups/, '')}`];
    if (!handler) throw new Error(`unexpected ${key}`);
    return handler({ url, method, options });
  };
}

function defaultRoutes(extra = {}) {
  const table = {
    'GET /api/admin/system-backups/status': () => json(statusPayload()),
    'GET /api/admin/system-backups/policy': () => json({ generation: 0, policy: defaultPolicy() }),
    ...extra,
  };
  return table;
}

function useComposable() {
  const active = ref(true);
  const scope = effectScope();
  const state = scope.run(() => backup.useSystemBackups(active, () => { windowEvents.push('access-lost'); }));
  return { active, scope, state };
}

const wait = (ms = 25) => new Promise((resolve) => setTimeout(resolve, ms));

beforeEach(() => {
  storage = new Map([['crf_token', TOKEN]]);
  windowEvents = [];
  fetchCalls = [];
  routes = defaultRoutes();
  confirmResult = 'confirm';
  messages = [];
  globalThis.localStorage = {
    getItem: (key) => storage.get(key) ?? null,
    setItem: (key, value) => storage.set(key, String(value)),
    removeItem: (key) => storage.delete(key),
  };
  globalThis.window = {
    addEventListener: () => {},
    removeEventListener: () => {},
    dispatchEvent: () => {},
  };
  ElMessage.success = (message) => messages.push(['success', message]);
  ElMessage.error = (message) => messages.push(['error', message]);
  ElMessage.warning = (message) => messages.push(['warning', message]);
  ElMessageBox.confirm = async () => confirmResult;
  routeFetch(routes);
  api.clearAllCache();
});

afterEach(() => {
  globalThis.fetch = originalFetch;
  globalThis.window = originalWindow;
  globalThis.document = originalDocument;
  URL.createObjectURL = originalCreateObjectURL;
  URL.revokeObjectURL = originalRevokeObjectURL;
  if (originalStorage === undefined) delete globalThis.localStorage;
  else globalThis.localStorage = originalStorage;
  api.clearAllCache();
});

describe('C7 frontend integration over the real composable/useApi transport', () => {
  it('loads fresh policy generation 0 and sends preview/save bound to expected_generation 0', async () => {
    const updated = defaultPolicy({ schedule: { enabled: true, time: '03:30' } });
    const preview = {
      preview_id: '55555555555555555555555555555555',
      preview_hash: HEX64,
      expires_at: '2026-12-15T06:20:00Z',
      current_generation: 0,
      policy: updated,
      cleanup: { eligible: 0, protected: 1, eligible_bytes: 0, projected_retained_bytes: 642337, warnings: [] },
    };
    routes['POST /api/admin/system-backups/policy/preview'] = () => json(preview);
    routes['PUT /api/admin/system-backups/policy'] = ({ options }) => {
      const body = JSON.parse(options.body);
      assert.equal(body.expected_generation, 0);
      assert.deepEqual(body.policy, updated);
      assert.equal(body.preview_id, preview.preview_id);
      assert.equal(body.preview_hash, preview.preview_hash);
      assert.equal(body.confirmed, true);
      return json({ generation: 1, policy: updated });
    };
    routeFetch(routes);
    const { scope, state } = useComposable();
    try {
      state.toggle();
      await wait();
      assert.equal(state.error.value, '');
      assert.equal(state.status.value.available, true);
      assert.equal(state.policy.value.generation, 0);
      state.openPolicyEditor();
      state.policyForm.value.scheduleTime = '03:30';
      await state.previewPolicy();
      assert.equal(state.error.value, '');
      assert.equal(state.policyPreview.value.preview_id, preview.preview_id);
      await state.savePolicy();
      assert.equal(state.policy.value.generation, 1);
      assert.equal(state.policy.value.policy.schedule.time, '03:30');
      assert.equal(state.error.value, '');
      assert.ok(messages.some(([kind, text]) => kind === 'success' && text === '完整备份策略已保存'));
    } finally {
      scope.stop();
    }
  });

  it('publishes a real hex32 project incarnation and record detail through validated responses', async () => {
    const detail = {
      set_id: SET_ID,
      project_id: 1,
      project_incarnation: INCARNATION,
      record: recordInfo(),
      snapshot: { schema_version: 1 },
      column_widths: {},
    };
    routes['GET /api/admin/system-backups/sets?page=1&limit=20'] = () =>
      json({ items: [setSummary()], total: 1, page: 1, limit: 20 });
    routes[`GET /api/admin/system-backups/sets/${SET_ID}`] = () => json({ set: setSummary() });
    routes[`GET /api/admin/system-backups/sets/${SET_ID}/projects?page=1&limit=20`] = () =>
      json({
        items: [{ project_id: 1, name: '项目甲', deleted: false, incarnation: INCARNATION, records_count: 1 }],
        total: 1,
        page: 1,
        limit: 20,
      });
    routes[`GET /api/admin/system-backups/sets/${SET_ID}/projects/1/records?page=1&limit=20`] = () =>
      json({ items: [recordInfo()], total: 1, page: 1, limit: 20 });
    routes[`GET /api/admin/system-backups/sets/${SET_ID}/projects/1/records/${RECORD_ID}`] = () => json(detail);
    routeFetch(routes);
    const { active, scope, state } = useComposable();
    try {
      state.toggle();
      await wait();
      await state.loadSets();
      await wait();
      assert.equal(state.selectedSet.value.id, SET_ID);
      await state.loadSetProjects();
      assert.equal(state.projects.value[0].incarnation, INCARNATION);
      state.openProject(state.projects.value[0]);
      await wait();
      assert.equal(state.records.value[0].id, RECORD_ID);
      await state.openRecord(state.records.value[0]);
      assert.equal(state.error.value, '');
      assert.equal(state.selectedRecord.value.project_incarnation, INCARNATION);
      assert.equal(state.selectedRecord.value.set_id, SET_ID);
      active.value = false;
      await wait();
      assert.equal(state.selectedSet.value, null);
      assert.equal(state.selectedRecord.value, null);
      assert.deepEqual(state.projects.value, []);
    } finally {
      scope.stop();
    }
  });

  it('rejects a non-hex integer incarnation without publishing the project page', async () => {
    routes['GET /api/admin/system-backups/sets?page=1&limit=20'] = () =>
      json({ items: [setSummary()], total: 1, page: 1, limit: 20 });
    routes[`GET /api/admin/system-backups/sets/${SET_ID}`] = () => json({ set: setSummary() });
    routes[`GET /api/admin/system-backups/sets/${SET_ID}/projects?page=1&limit=20`] = () =>
      json({
        items: [{ project_id: 1, name: '项目甲', deleted: false, incarnation: 3, records_count: 1 }],
        total: 1,
        page: 1,
        limit: 20,
      });
    routeFetch(routes);
    const { scope, state } = useComposable();
    try {
      state.toggle();
      await wait();
      await state.loadSets();
      await wait();
      await state.loadSetProjects();
      assert.deepEqual(state.projects.value, []);
      assert.match(state.error.value, /备份项目读取失败/);
      assert.equal(state.selectedProject.value, null);
    } finally {
      scope.stop();
    }
  });

  it('surfaces status warnings, unknown storage and paged list parameters as returned', async () => {
    const warnings = [{ code: 'SYSTEM_BACKUP_STORAGE_UNKNOWN', detail: '无法确认备份存储可用空间与同盘状态。' }];
    routes['GET /api/admin/system-backups/status'] = () =>
      json(
        statusPayload({
          storage: { ...statusPayload().storage, free_bytes: null, same_device: null, c6_reserve_bytes: null },
          clock_warning: '检测到时钟回拨，自动定时暂缓',
          warnings,
        }),
      );
    routes[`GET /api/admin/system-backups/sets/${SET_ID}`] = () => json({ set: setSummary() });
    routes['GET /api/admin/system-backups/sets?page=2&limit=20'] = () =>
      json({ items: [], total: 1, page: 2, limit: 20 });
    routes[`GET /api/admin/system-backups/sets/${SET_ID}/projects?page=2&limit=20`] = () =>
      json({ items: [], total: 1, page: 2, limit: 20 });
    routes[`GET /api/admin/system-backups/sets/${SET_ID}/projects/1/records?page=2&limit=20`] = () =>
      json({ items: [], total: 1, page: 2, limit: 20 });
    routeFetch(routes);
    const { scope, state } = useComposable();
    try {
      state.toggle();
      await wait();
      assert.deepEqual(state.status.value.warnings, warnings);
      assert.equal(state.status.value.storage.free_bytes, null);
      assert.equal(state.status.value.storage.same_device, null);
      assert.equal(state.status.value.storage.c6_reserve_bytes, null);
      assert.equal(state.status.value.clock_warning, '检测到时钟回拨，自动定时暂缓');
      await state.loadSets(2);
      assert.equal(state.setsPage.value, 2);
      await state.openSet(SET_ID);
      await state.loadSetProjects(2);
      assert.equal(state.projectsPage.value, 2);
      state.selectedProject.value = {
        project_id: 1,
        name: '项目甲',
        deleted: false,
        incarnation: INCARNATION,
        records_count: 1,
      };
      await state.loadRecords(2);
      assert.equal(state.recordsPage.value, 2);
      const urls = fetchCalls.map((call) => call.url);
      assert.ok(urls.includes('/api/admin/system-backups/sets?page=2&limit=20'));
      assert.ok(urls.includes(`/api/admin/system-backups/sets/${SET_ID}/projects?page=2&limit=20`));
      assert.ok(urls.includes(`/api/admin/system-backups/sets/${SET_ID}/projects/1/records?page=2&limit=20`));
    } finally {
      scope.stop();
    }
  });

  it('drops a late sets response after deactivation resets the lifetime', async () => {
    let release;
    const pending = new Promise((resolve) => {
      release = resolve;
    });
    routes['GET /api/admin/system-backups/sets?page=1&limit=20'] = () => pending;
    routeFetch(routes);
    const { active, scope, state } = useComposable();
    try {
      state.toggle();
      await wait();
      const loading = state.loadSets();
      await wait();
      active.value = false;
      release(json({ items: [setSummary()], total: 1, page: 1, limit: 20 }));
      await loading;
      assert.deepEqual(state.sets.value, []);
      assert.equal(state.selectedSet.value, null);
      assert.equal(state.error.value, '');
    } finally {
      scope.stop();
    }
  });

  it('downloads a verified original through getOriginal and rejects index mismatch', async () => {
    const bytes = new Uint8Array([80, 75, 3, 4]);
    const sha = 'b'.repeat(64);
    routes['GET /api/admin/system-backups/sets?page=1&limit=20'] = () =>
      json({ items: [setSummary()], total: 1, page: 1, limit: 20 });
    routes[`GET /api/admin/system-backups/sets/${SET_ID}`] = () => json({ set: setSummary() });
    routes[`GET /api/admin/system-backups/sets/${SET_ID}/projects?page=1&limit=20`] = () =>
      json({
        items: [{ project_id: 1, name: '项目甲', deleted: false, incarnation: INCARNATION, records_count: 1 }],
        total: 1,
        page: 1,
        limit: 20,
      });
    routes[`GET /api/admin/system-backups/sets/${SET_ID}/projects/1/records?page=1&limit=20`] = () =>
      json({ items: [recordInfo({ artifacts: [{ kind: 'ecrf', byte_count: 4, sha256: sha }] })], total: 1, page: 1, limit: 20 });
    let headerSha = sha;
    routes[`GET /api/admin/system-backups/sets/${SET_ID}/projects/1/records/${RECORD_ID}/originals/ecrf`] = () =>
      new Response(bytes, {
        status: 200,
        headers: {
          'Content-Type': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
          'X-CRF-Original-SHA256': headerSha,
          'Cache-Control': 'no-store',
        },
      });
    routeFetch(routes);
    const clicked = [];
    let revoked = 0;
    URL.createObjectURL = () => 'blob:synthetic-original';
    URL.revokeObjectURL = () => {
      revoked += 1;
    };
    globalThis.document = {
      createElement: () => ({ click: () => clicked.push('click'), download: '' }),
    };
    const { scope, state } = useComposable();
    try {
      state.toggle();
      await wait();
      await state.loadSets();
      await wait();
      await state.loadSetProjects();
      state.openProject(state.projects.value[0]);
      await wait();
      await state.downloadOriginal(state.records.value[0], 'ecrf');
      assert.equal(state.error.value, '');
      assert.deepEqual(clicked, ['click']);
      assert.equal(revoked, 1);
      const originalCall = fetchCalls.find((call) => call.url.endsWith('/originals/ecrf'));
      assert.ok(originalCall);
      // Exact header mismatch between bytes index and response must not trigger a download.
      headerSha = 'd'.repeat(64);
      clicked.length = 0;
      await state.downloadOriginal(state.records.value[0], 'ecrf');
      assert.match(state.error.value, /原件下载失败/);
      assert.deepEqual(clicked, []);
      assert.ok(state.selectedSet.value && state.selectedRecord.value === null);
    } finally {
      scope.stop();
    }
  });

  it('streams a full-set ZIP Response into the selected writable sink without blob fallback', async () => {
    const payload = new Uint8Array([80, 75, 3, 4, 9, 8, 7, 6]);
    routes['GET /api/admin/system-backups/sets?page=1&limit=20'] = () =>
      json({ items: [setSummary()], total: 1, page: 1, limit: 20 });
    routes[`GET /api/admin/system-backups/sets/${SET_ID}`] = () => json({ set: setSummary() });
    routes[`GET /api/admin/system-backups/sets/${SET_ID}/download`] = () =>
      new Response(payload, {
        status: 200,
        headers: {
          'Content-Length': String(payload.byteLength),
          'Content-Type': 'application/zip',
          'Content-Disposition': `attachment; filename="system-backup-${SET_ID}.zip"`,
          'Cache-Control': 'no-store',
        },
      });
    routeFetch(routes);
    const sink = {
      chunks: [],
      events: [],
      async write(chunk) {
        this.chunks.push(new Uint8Array(chunk));
      },
      async close() {
        this.events.push('close');
      },
      async abort() {
        this.events.push('abort');
      },
    };
    globalThis.window = {
      addEventListener: () => {},
      removeEventListener: () => {},
      dispatchEvent: () => {},
      showSaveFilePicker: async () => ({ createWritable: async () => sink, remove: async () => {} }),
    };
    const { scope, state } = useComposable();
    try {
      state.toggle();
      await wait();
      await state.loadSets();
      await wait();
      await state.downloadFullSet();
      assert.equal(state.error.value, '');
      assert.deepEqual(sink.events, ['close']);
      assert.deepEqual([...sink.chunks].flatMap((chunk) => [...chunk]), [...payload]);
      assert.ok(messages.some(([kind]) => kind === 'success'));
      const downloadCall = fetchCalls.find((call) => call.url.endsWith('/download'));
      assert.ok(downloadCall);
      assert.equal(downloadCall.options.cache, 'no-store');
      assert.equal(downloadCall.options.headers.Authorization, `Bearer ${TOKEN}`);
    } finally {
      scope.stop();
    }
  });

  it('keeps an unknown manual run outcome for explicit by-request lookup without automatic repeat', async () => {
    let posts = 0;
    let lookupSeen = null;
    const baseFetch = globalThis.fetch;
    globalThis.fetch = async (input, options = {}) => {
      const url = urlOf(input);
      if (url.includes('/runs/by-request/')) {
        lookupSeen = url;
        return json({ run_id: RUN_ID, status: 'complete' });
      }
      if ((options.method || 'GET') === 'POST' && url.endsWith('/runs')) {
        posts += 1;
        const body = JSON.parse(options.body);
        assert.match(body.request_id, /^[0-9a-f]{32}$/);
        assert.equal(body.confirmed, true);
        return json({ detail: '系统备份内部错误，未完成', code: 'SYSTEM_BACKUP_INTERNAL' }, 500);
      }
      return baseFetch(input, options);
    };
    const { scope, state } = useComposable();
    try {
      state.toggle();
      await wait();
      await state.requestManualBackup();
      assert.equal(posts, 1);
      assert.equal(state.manualUnknown.value, true);
      assert.match(state.manualRequestId.value, /^[0-9a-f]{32}$/);
      await wait(60);
      assert.equal(posts, 1);
      await state.lookupRequest();
      assert.ok(lookupSeen.endsWith(`/runs/by-request/${state.manualRequestId.value}`));
      assert.equal(state.manualUnknown.value, false);
      assert.equal(state.manualRunId.value, RUN_ID);
      assert.equal(state.manualStatus.value, 'complete');
      assert.equal(posts, 1);
    } finally {
      scope.stop();
    }
  });
});
