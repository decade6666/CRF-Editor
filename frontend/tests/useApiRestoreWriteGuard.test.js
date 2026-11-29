import { afterEach, beforeEach, test } from 'node:test';
import assert from 'node:assert/strict';
import { api } from '../src/composables/useApi.js';

const ORIGINAL_FETCH = globalThis.fetch;
const ORIGINAL_STORAGE = globalThis.localStorage;
const TAG = '"crf-design-v1:p5:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa:r3"';
const AFTER = '"crf-design-v1:p5:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa:r9"';
let requests;
let store;

function respond(data, { status = 200, revision = AFTER, beforeRevision } = {}) {
  return new Response(status === 204 ? null : JSON.stringify(data), {
    status,
    headers: {
      ...(revision ? { 'X-CRF-Design-Revision': revision } : {}),
      ...(beforeRevision ? { 'X-CRF-Design-Before-Revision': beforeRevision } : {}),
    },
  });
}

beforeEach(() => {
  requests = [];
  store = new Map([['crf_token', 'session-a']]);
  globalThis.localStorage = {
    getItem: (key) => store.get(key) ?? null,
    setItem: (key, value) => store.set(key, String(value)),
    removeItem: (key) => store.delete(key),
  };
  api.clearAllCache();
  globalThis.fetch = async (url, options) => {
    requests.push({ url, options });
    return respond({ id: 5 });
  };
});

afterEach(() => {
  globalThis.fetch = ORIGINAL_FETCH;
  if (ORIGINAL_STORAGE === undefined) delete globalThis.localStorage;
  else globalThis.localStorage = ORIGINAL_STORAGE;
  api.clearAllCache();
});

test('profile metadata PUT sends the original FormData and frozen tag with browser-owned multipart headers', async () => {
  const form = new FormData();
  form.append('metadata', JSON.stringify({ name: 'local draft' }));
  form.append('logo_action', 'keep');

  const result = await api.putWithMetadata('/api/projects/5/profile', form, {
    revision: TAG,
    headers: { 'content-type': 'application/json', 'X-Request-Test': 'kept' },
  });

  assert.deepEqual(result, { data: { id: 5 }, revision: AFTER });
  assert.equal(requests.length, 1);
  assert.equal(requests[0].options.body, form);
  assert.equal(requests[0].options.headers['If-Match'], TAG);
  assert.equal(requests[0].options.headers.Authorization, 'Bearer session-a');
  assert.equal(requests[0].options.headers['X-Request-Test'], 'kept');
  assert.equal(Object.keys(requests[0].options.headers).some((key) => key.toLowerCase() === 'content-type'), false);
});

test('ordinary JSON PUT keeps its existing JSON body and content type', async () => {
  await api.put('/api/forms/7', { name: 'json caller' });

  assert.equal(requests[0].options.body, JSON.stringify({ name: 'json caller' }));
  assert.equal(requests[0].options.headers['Content-Type'], 'application/json');
});

test('profile without an opening revision fails locally without a request', async () => {
  await assert.rejects(api.putWithMetadata('/api/projects/5/profile', new FormData()), (error) =>
    error.status === 428 && error.code === 'PRECONDITION_REQUIRED');
  assert.equal(requests.length, 0);
});

test('profile identity rejection preserves the request tag and never reads or retries', async () => {
  globalThis.fetch = async (url, options) => {
    requests.push({ url, options });
    return respond({ detail: '项目身份已变化，当前输入已保留', code: 'STALE_STATE' }, { status: 409, revision: null });
  };

  await assert.rejects(api.putWithMetadata('/api/projects/5/profile', new FormData(), { revision: TAG }), (error) =>
    error.status === 409 && error.code === 'STALE_STATE' && !error.committed);
  assert.equal(requests.length, 1);
  assert.equal(requests[0].options.headers['If-Match'], TAG);
});

test('committed profile without metadata is not safely retryable', async () => {
  globalThis.fetch = async (url, options) => {
    requests.push({ url, options });
    return respond({ id: 5 }, { revision: null });
  };

  await assert.rejects(api.putWithMetadata('/api/projects/5/profile', new FormData(), { revision: TAG }), (error) =>
    error.committed === true && error.code === 'REVISION_UNAVAILABLE');
  assert.equal(requests.length, 1);
});

test('profile success invalidates the paired project cache', async () => {
  await api.cachedGetWithMetadata('/api/projects/5');
  await api.putWithMetadata('/api/projects/5/profile', new FormData(), { revision: TAG });
  await api.cachedGetWithMetadata('/api/projects/5');

  assert.deepEqual(requests.map(({ options }) => options.method || 'GET'), ['GET', 'PUT', 'GET']);
});

test('a multipart response from a departed auth session cannot replace the current session', async () => {
  let finish;
  globalThis.fetch = (url, options) => {
    requests.push({ url, options });
    return new Promise((resolve) => { finish = resolve; });
  };
  const pending = api.putWithMetadata('/api/projects/5/profile', new FormData(), { revision: TAG });
  store.set('crf_token', 'session-b');
  finish(new Response(JSON.stringify({ id: 5 }), {
    headers: { 'X-CRF-Design-Revision': AFTER, 'X-Refreshed-Token': 'session-a-refreshed' },
  }));

  await pending;
  assert.equal(store.get('crf_token'), 'session-b');
});

test('whole-form copy supplies only its frozen tag while keeping actual optional transition metadata', async () => {
  globalThis.fetch = async (url, options) => {
    requests.push({ url, options });
    return respond({ id: 8 }, { beforeRevision: AFTER });
  };

  const result = await api.postWithTransitionMetadata('/api/forms/7/copy', {}, { revision: TAG });

  assert.equal(requests.length, 1);
  assert.equal(requests[0].options.headers['If-Match'], TAG);
  assert.deepEqual(result, { data: { id: 8 }, beforeRevision: AFTER, revision: AFTER });
});

test('an explicitly absent copy seed fails before sending rather than silently downgrading to an exempt create', async () => {
  await assert.rejects(api.postWithTransitionMetadata('/api/forms/7/copy', {}, { revision: null }), (error) =>
    error.status === 428 && error.code === 'PRECONDITION_REQUIRED');
  assert.equal(requests.length, 0);
});

test('missing transition headers remain a successful copy without a proven own edge', async () => {
  globalThis.fetch = async (url, options) => {
    requests.push({ url, options });
    return respond({ id: 8 }, { revision: null });
  };

  const result = await api.postWithTransitionMetadata('/api/forms/7/copy', {}, { revision: TAG });

  assert.deepEqual(result, { data: { id: 8 }, beforeRevision: null, revision: null });
  assert.equal(requests[0].options.headers['If-Match'], TAG);
});
