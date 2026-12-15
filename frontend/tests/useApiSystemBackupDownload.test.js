import { afterEach, beforeEach, test } from 'node:test';
import assert from 'node:assert/strict';
import { api, getApiSessionGeneration } from '../src/composables/useApi.js';

const TOKEN = 'synthetic-browser-session';
const CAP = 16 * 1024 ** 3 + 128 * 1024 ** 2;
const originalFetch = globalThis.fetch;
const originalStorage = globalThis.localStorage;
const originalWindow = globalThis.window;
let storage;

// 只模拟 fetch 边界（服务器响应），writable sink 也是测试替身；不触及真实文件选择器或真实网络。
function bodyFrom(chunks) {
  let index = 0;
  const body = {
    cancelCalls: 0,
    released: 0,
    getReader() {
      return {
        async read() {
          if (index >= chunks.length) return { done: true, value: undefined };
          const value = chunks[index++];
          return { done: false, value };
        },
        async cancel() {
          index = chunks.length;
        },
        releaseLock() {
          body.released += 1;
        },
      };
    },
    async cancel() {
      body.cancelCalls += 1;
      index = chunks.length;
    },
  };
  return body;
}

function sinkRecorder({ failOnWrite = -1, failAbort = false, onWrite = null } = {}) {
  const writes = [];
  const events = [];
  let chunks = 0;
  return {
    writes,
    events,
    async write(chunk) {
      if (chunks === failOnWrite) throw new Error('disk sink write failed');
      if (typeof onWrite === 'function') onWrite(chunks);
      chunks += 1;
      writes.push(chunk);
    },
    async close() {
      events.push('close');
    },
    async abort() {
      events.push('abort');
      if (failAbort) throw new Error('sink abort failed');
    },
  };
}

function response({ status = 200, headers = {}, chunks = [], okOverride } = {}) {
  return {
    ok: okOverride ?? (status >= 200 && status < 300),
    status,
    headers: new Headers(headers),
    body: bodyFrom(chunks),
    text: async () => '',
    // 若实现误用整块 blob/arrayBuffer，测试会暴露该调用
    blob: async () => {
      throw new Error('must not buffer whole body as Blob');
    },
    arrayBuffer: async () => {
      throw new Error('must not buffer whole body as ArrayBuffer');
    },
  };
}

function stubFetch(fn) {
  let calls = 0;
  globalThis.fetch = async (url, options) => {
    calls += 1;
    return fn(url, options, calls);
  };
  return () => calls;
}

beforeEach(() => {
  storage = new Map([['crf_token', TOKEN]]);
  globalThis.localStorage = {
    getItem: (key) => storage.get(key) ?? null,
    setItem: (key, value) => storage.set(key, String(value)),
    removeItem: (key) => storage.delete(key),
  };
  globalThis.window = { dispatchEvent: () => {} };
  api.clearAllCache();
});

afterEach(() => {
  globalThis.fetch = originalFetch;
  globalThis.window = originalWindow;
  if (originalStorage === undefined) delete globalThis.localStorage;
  else globalThis.localStorage = originalStorage;
  api.clearAllCache();
});

test('streams bounded chunks to the writable sink, checks length/type and closes on success', async () => {
  const chunks = [new Uint8Array([1, 2, 3]), new Uint8Array([4, 5])];
  const calls = stubFetch(() =>
    response({
      headers: {
        'Content-Length': '5',
        'Content-Type': 'application/zip',
        'Content-Disposition': 'attachment; filename="system-backup.zip"',
      },
      chunks,
    }),
  );
  const sink = sinkRecorder();
  const progress = [];
  const result = await api.downloadSystemBackup('/api/admin/system-backups/sets/abc/download', sink, {
    onProgress: (value) => progress.push({ ...value }),
  });

  assert.equal(calls(), 1);
  assert.equal(sink.writes.length, 2);
  assert.deepEqual(sink.events, ['close']);
  assert.equal(result.bytesWritten, 5);
  assert.match(result.contentDisposition || '', /system-backup\.zip/);
  assert.equal(progress.at(-1).received, 5);
  assert.equal(progress.at(-1).total, 5);
});

test('sends bearer token and no-store against the subpath-safe apiUrl', async () => {
  let seenUrl = null;
  let seenOptions = null;
  stubFetch((url, options) => {
    seenUrl = url;
    seenOptions = options;
    return response({ headers: { 'Content-Length': '2', 'Content-Type': 'application/zip' }, chunks: [new Uint8Array([9, 9])] });
  });
  const sink = sinkRecorder();
  await api.downloadSystemBackup('/api/admin/system-backups/sets/abc/download', sink);
  assert.equal(String(seenUrl), '/api/admin/system-backups/sets/abc/download');
  assert.equal(seenOptions.headers.Authorization, `Bearer ${TOKEN}`);
  assert.equal(seenOptions.cache, 'no-store');
  assert.equal(seenOptions.method, undefined);
});

test('rejects a missing/invalid Content-Length or wrong Content-Type before writing', async () => {
  for (const headers of [
    { 'Content-Type': 'application/zip' },
    { 'Content-Length': '0', 'Content-Type': 'application/zip' },
    { 'Content-Length': '-1', 'Content-Type': 'application/zip' },
    { 'Content-Length': String(CAP + 1), 'Content-Type': 'application/zip' },
    { 'Content-Length': '5', 'Content-Type': 'text/html' },
  ]) {
    stubFetch(() => response({ headers, chunks: [new Uint8Array([1])] }));
    const sink = sinkRecorder();
    await assert.rejects(api.downloadSystemBackup('/api/admin/system-backups/sets/abc/download', sink));
    assert.equal(sink.writes.length, 0);
  }
});

test('enforces the actual byte cap and aborts both source and sink on overflow', async () => {
  const big = new Uint8Array(4);
  const calls = stubFetch(() =>
    response({ headers: { 'Content-Length': '4', 'Content-Type': 'application/zip' }, chunks: [big, big] }),
  );
  const sink = sinkRecorder();
  await assert.rejects(
    api.downloadSystemBackup('/api/admin/system-backups/sets/abc/download', sink, { maxBytes: 4 }),
  );
  assert.equal(calls(), 1);
  assert.ok(sink.events.includes('abort'));
  assert.ok(!sink.events.includes('close'));
});

test('aborts source and sink on a writable sink write error without retrying', async () => {
  const calls = stubFetch(() =>
    response({
      headers: { 'Content-Length': '6', 'Content-Type': 'application/zip' },
      chunks: [new Uint8Array([1, 2, 3]), new Uint8Array([4, 5, 6])],
    }),
  );
  const sink = sinkRecorder({ failOnWrite: 0 });
  await assert.rejects(api.downloadSystemBackup('/api/admin/system-backups/sets/abc/download', sink));
  assert.equal(calls(), 1);
  assert.ok(sink.events.includes('abort'));
  assert.ok(!sink.events.includes('close'));
});

test('aborts on caller cancellation via AbortSignal and never treats it as success', async () => {
  const controller = new AbortController();
  let reads = 0;
  stubFetch(() => ({
    ok: true,
    status: 200,
    headers: new Headers({ 'Content-Length': '8', 'Content-Type': 'application/zip' }),
    body: {
      getReader() {
        return {
          read: () => {
            reads += 1;
            if (reads === 1) return Promise.resolve({ done: false, value: new Uint8Array([1]) });
            return new Promise(() => {});
          },
          cancel: async () => {},
        };
      },
    },
    blob: async () => {
      throw new Error('no blob');
    },
    arrayBuffer: async () => {
      throw new Error('no arraybuffer');
    },
  }));
  const sink = sinkRecorder();
  const pending = api.downloadSystemBackup('/api/admin/system-backups/sets/abc/download', sink, {
    signal: controller.signal,
  });
  // 让第一批写入完成后取消
  await new Promise((resolve) => setTimeout(resolve, 0));
  controller.abort();
  await assert.rejects(pending);
  assert.ok(sink.events.includes('abort'));
});

test('rejects a token rotation mid-flight and aborts without whole-file buffering', async () => {
  let resolveSecond;
  let readCount = 0;
  const second = new Promise((resolve) => {
    resolveSecond = resolve;
  });
  const cancel = () => {};
  stubFetch(() => ({
    ok: true,
    status: 200,
    headers: new Headers({ 'Content-Length': '2', 'Content-Type': 'application/zip' }),
    body: {
      getReader() {
        return {
          read: () => {
            readCount += 1;
            if (readCount === 1) return Promise.resolve({ done: false, value: new Uint8Array([1]) });
            return second;
          },
          cancel,
        };
      },
    },
    blob: async () => {
      throw new Error('no blob');
    },
    arrayBuffer: async () => {
      throw new Error('no arraybuffer');
    },
  }));
  const sink = sinkRecorder();
  const pending = api.downloadSystemBackup('/api/admin/system-backups/sets/abc/download', sink);
  // 等到第一批写入完成、进入第二块读取
  await new Promise((resolve) => setTimeout(resolve, 0));
  // 请求进行中轮换令牌：旧会话的后续块不得写入 sink 后成功。
  storage.set('crf_token', 'rotated-token');
  getApiSessionGeneration();
  resolveSecond({ done: false, value: new Uint8Array([2]) });
  await assert.rejects(pending);
  assert.ok(sink.events.includes('abort'));
  assert.ok(!sink.events.includes('close'));
});

test('routes 401 through the existing auth-expired handling and never writes to the sink', async () => {
  const dispatch = [];
  globalThis.window = { dispatchEvent: (event) => dispatch.push(event) };
  stubFetch(() => response({ status: 401, headers: { 'Content-Type': 'application/json' }, chunks: [] }));
  const sink = sinkRecorder();
  await assert.rejects(api.downloadSystemBackup('/api/admin/system-backups/sets/abc/download', sink));
  assert.equal(sink.writes.length, 0);
  assert.equal(storage.has('crf_token'), false);
  assert.ok(dispatch.some((event) => event.type === 'crf:auth-expired'));
});

// E1：fetch 阶段网络失败时，调用方打开的可写 sink 必须被中止，源响应必须被取消，且原错误不被清理错误替换。
test('aborts the caller sink and cancels the source when fetch rejects before validation', async () => {
  stubFetch(() => Promise.reject(new TypeError('network down')));
  const sink = sinkRecorder();
  await assert.rejects(api.downloadSystemBackup('/api/admin/system-backups/sets/abc/download', sink), /network down/);
  assert.ok(sink.events.includes('abort'), 'sink must be aborted on pre-validation network failure');
  assert.ok(!sink.events.includes('close'));
});

test('aborts the caller sink and cancels the response body when Content-Type is invalid', async () => {
  let body = null;
  stubFetch(() => {
    const built = response({ headers: { 'Content-Length': '5', 'Content-Type': 'text/html' }, chunks: [new Uint8Array([1])] });
    body = built.body;
    return built;
  });
  const sink = sinkRecorder();
  await assert.rejects(api.downloadSystemBackup('/api/admin/system-backups/sets/abc/download', sink));
  assert.ok(sink.events.includes('abort'));
  assert.ok(sink.events.length === 1 && sink.events[0] === 'abort', 'no close/commit of an invalid stream');
  assert.ok(body.cancelCalls >= 1, 'invalid response source must be cancelled');
});

test('aborts the caller sink when Content-Length is invalid or over the cap', async () => {
  for (const headers of [
    { 'Content-Type': 'application/zip' },
    { 'Content-Length': String(CAP + 1), 'Content-Type': 'application/zip' },
  ]) {
    stubFetch(() => response({ headers, chunks: [new Uint8Array([1])] }));
    const sink = sinkRecorder();
    await assert.rejects(api.downloadSystemBackup('/api/admin/system-backups/sets/abc/download', sink));
    assert.equal(sink.writes.length, 0);
    assert.ok(sink.events.includes('abort'), 'sink must be aborted when length is unusable');
    assert.ok(!sink.events.includes('close'));
  }
});

test('aborts the caller sink when the body cannot be streamed', async () => {
  stubFetch(() => ({
    ok: true,
    status: 200,
    headers: new Headers({ 'Content-Length': '5', 'Content-Type': 'application/zip' }),
    body: null,
    text: async () => '',
  }));
  const sink = sinkRecorder();
  await assert.rejects(api.downloadSystemBackup('/api/admin/system-backups/sets/abc/download', sink));
  assert.ok(sink.events.includes('abort'));
});

test('releases the reader and preserves the original error when abort cleanup itself fails', async () => {
  const big = new Uint8Array(4);
  let body = null;
  stubFetch(() => {
    const built = response({ headers: { 'Content-Length': '4', 'Content-Type': 'application/zip' }, chunks: [big, big] });
    body = built.body;
    return built;
  });
  const sink = sinkRecorder({ failAbort: true });
  await assert.rejects(
    api.downloadSystemBackup('/api/admin/system-backups/sets/abc/download', sink, { maxBytes: 4 }),
    (error) => error && /上限/.test(error.message),
    'original overflow error must survive a failing sink.abort()',
  );
  assert.equal(body.released, 1, 'reader lock must be released after failure');
});

test('does not close a short stream and aborts the sink when received bytes differ from declared', async () => {
  const calls = stubFetch(() =>
    response({ headers: { 'Content-Length': '8', 'Content-Type': 'application/zip' }, chunks: [new Uint8Array([1, 2])] }),
  );
  const sink = sinkRecorder();
  await assert.rejects(api.downloadSystemBackup('/api/admin/system-backups/sets/abc/download', sink));
  assert.equal(calls(), 1);
  assert.ok(sink.events.includes('abort'));
  assert.ok(!sink.events.includes('close'), 'incomplete stream must never be closed/committed');
});

test('aborts and never closes when the session rotates before the final close boundary', async () => {
  let rotateAfterWrite = true;
  stubFetch(() =>
    response({ headers: { 'Content-Length': '2', 'Content-Type': 'application/zip' }, chunks: [new Uint8Array([1, 2])] }),
  );
  const sink = sinkRecorder({
    onWrite: () => {
      // 最后一块写入后、close 之前轮换令牌：不得把已写入内容当作成功关闭。
      if (rotateAfterWrite) {
        rotateAfterWrite = false;
        storage.set('crf_token', 'rotated-token');
        getApiSessionGeneration();
      }
    },
  });
  await assert.rejects(api.downloadSystemBackup('/api/admin/system-backups/sets/abc/download', sink));
  assert.ok(sink.events.includes('abort'));
  assert.ok(!sink.events.includes('close'));
});
