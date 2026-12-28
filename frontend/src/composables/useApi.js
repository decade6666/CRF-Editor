// 解析后端错误响应
// 兼容 FastAPI/Pydantic 的数组型 detail（422 Unprocessable Content）
async function _parseError(r) {
  const text = await r.text();
  try {
    const j = JSON.parse(text);
    const detail = j.detail;
    if (!detail) return { message: text, code: j.code };
    // Pydantic 验证错误：detail 是数组，每项含 loc/msg/type
    if (Array.isArray(detail)) {
      return {
        message: detail
          .map((e) => {
            const loc = Array.isArray(e.loc) ? e.loc.join(' → ') : '';
            return loc ? `${loc}: ${e.msg}` : e.msg;
          })
          .join('；'),
        code: j.code,
      };
    }
    // 普通字符串 detail
    return { message: typeof detail === 'string' ? detail : text, code: j.code };
  } catch {
    return { message: text };
  }
}

const _REFRESHED_TOKEN_HEADER = 'x-refreshed-token';
const _MAINTENANCE_CODES = new Set(['recovery_in_progress', 'recovery_blocked']);
const _MAINTENANCE_SAFE_MESSAGE = '服务正在维护，本次请求未完成；请在维护结束后手动检查并重试';
const _MAINTENANCE_WRITE_BLOCKED_MESSAGE = '服务正在维护，本次操作未提交；请在维护结束后手动检查并重试';

// 已挂载的普通工作区持有者：只有它接受维护通知时才暂停共享写入并展示保护。
// 这不是服务端准入：仅阻止浏览器本地继续发送新写入，不排队、不自动重发。
let _maintenanceOwner = null;

export function registerMaintenanceOwner(owner) {
  _maintenanceOwner = owner;
  return () => {
    if (_maintenanceOwner === owner) _maintenanceOwner = null;
  };
}

export function isMaintenanceHoldActive() {
  return Boolean(_maintenanceOwner?.heldCode());
}

function _refusePausedWrite() {
  const code = _maintenanceOwner?.heldCode();
  if (code) throw _createHttpError(_MAINTENANCE_WRITE_BLOCKED_MESSAGE, 503, code);
}

// ── 部署 base ──
// Vite 构建期注入 BASE_URL（等于 vite.config.js 的 base，默认 '/'）。
// node --test 直接 import 本模块时 import.meta.env 不存在 → 退回根路径，apiUrl 为恒等函数。

// 工厂：'/' 或相对 base（如 './'）→ 恒等；'/crf/' → 前缀 '/crf'
export function makeApiUrl(base) {
  const _basePrefix = /^\/.+/.test(String(base)) ? String(base).replace(/\/+$/, '') : '';
  // 给同源 API 路径补部署前缀：'/api/x' → '/crf/api/x'；根路径部署下原样返回
  return function apiUrl(path) {
    if (!_basePrefix || typeof path !== 'string') return path;
    if (/^[a-z][a-z0-9+.-]*:/i.test(path) || path.startsWith('//')) return path;
    if (!path.startsWith('/')) return path;
    if (path === _basePrefix || path.startsWith(_basePrefix + '/')) return path;
    return _basePrefix + path;
  };
}

const _viteEnv = typeof import.meta !== 'undefined' && import.meta ? import.meta.env : undefined;
const apiUrl = makeApiUrl((_viteEnv && _viteEnv.BASE_URL) || '/');

// 会话令牌守卫（跨栈契约 §3 第 4、5 条）：请求先记下发起时用的令牌，
// 响应到达时只有令牌未变（未登出 / 未换用户 / 无他标签页登录）才允许写回刷新令牌或触发登出，
// 免得迟到的响应污染新会话。未带令牌的请求捕获值为 null，按普通值参与比较。
let _knownSessionToken;
let _sessionGeneration = 0;

// 刷新令牌仍属于同一会话；登出/换账号则使缓存和编辑中异步回调一起失效。
export function getApiSessionGeneration() {
  const current = localStorage.getItem('crf_token');
  if (current !== _knownSessionToken) {
    _knownSessionToken = current;
    _sessionGeneration += 1;
    clearAllCache();
  }
  return _sessionGeneration;
}

function _buildRequestAuth(extraHeaders = {}) {
  // 用同一次存储读取绑定请求头、维护通知和登录状态检查。
  const sentGeneration = getApiSessionGeneration();
  const token = _knownSessionToken;

  async function _checkStatus(r, sentToken) {
    if (r.status === 401) {
      if (_isCurrentSession(sentToken)) _handle401();
      throw _createHttpError('登录已过期，请重新登录', r.status);
    }
    if (!r.ok) {
      const { message, code } = await _parseError(r);
      if (r.status === 503 && _MAINTENANCE_CODES.has(code)) {
        // 本页续期不改变会话世代。解析响应期间若已换号，旧通知不得锁住新工作区。
        if (getApiSessionGeneration() === sentGeneration) _maintenanceOwner?.notify(code);
        throw _createHttpError(_MAINTENANCE_SAFE_MESSAGE, r.status, code);
      }
      throw _createHttpError(message || (r.status === 429 ? '操作过于频繁，请稍后重试' : '请求失败'), r.status, code);
    }
    if (_isCurrentSession(sentToken)) _storeRefreshedToken(r);
  }

  return {
    headers: token ? { ...extraHeaders, Authorization: `Bearer ${token}` } : { ...extraHeaders },
    checkStatus: (r) => _checkStatus(r, token),
  };
}

function _isCurrentSession(sentToken) {
  return localStorage.getItem('crf_token') === sentToken;
}

function _getAuthHeaders() {
  return _buildRequestAuth().headers;
}

export { _getAuthHeaders as getAuthHeaders, apiUrl };

function _storeRefreshedToken(r) {
  const refreshedToken = r.headers.get(_REFRESHED_TOKEN_HEADER);
  if (refreshedToken) {
    localStorage.setItem('crf_token', refreshedToken);
    _knownSessionToken = refreshedToken;
  }
}

function _handle401() {
  localStorage.removeItem('crf_token');
  window.dispatchEvent(new CustomEvent('crf:auth-expired'));
}

function _createHttpError(message, status, code) {
  const error = new Error(message);
  error.status = status;
  if (typeof code === 'string') error.code = code;
  return error;
}

// ── 内存缓存层 ──
const _cache = new Map(); // key → { data, ts }
const _pending = new Map(); // key → Promise（去重并发请求）
// 缓存世代：任何 invalidate/clear 都会自增，在途 cachedGet 写回前比对世代，
// 防止「写操作先失效缓存、旧请求后到」把过期数据重新写进 30s TTL 缓存（2.10 根因 b）
let _cacheGeneration = 0;

// 按URL前缀清除缓存
function invalidateCache(urlPrefix) {
  for (const key of _cache.keys()) {
    if (key.startsWith(urlPrefix)) _cache.delete(key);
  }
  for (const key of _pending.keys()) {
    if (key.startsWith(urlPrefix)) _pending.delete(key);
  }
  _cacheGeneration += 1;
}

// 清除全部缓存
function clearAllCache() {
  _cache.clear();
  _pending.clear();
  _cacheGeneration += 1;
}

// 数据变更后自动失效相关缓存
function _autoInvalidate(url) {
  // /api/projects/1/field-definitions → 失效 /api/projects/1/
  // /api/projects/1 → 失效 /api/projects
  const parts = url.split('/');
  if (parts.length >= 4) {
    // 失效到 /api/projects/{id}/ 级别
    invalidateCache(parts.slice(0, 4).join('/'));
  }
  // 同时失效完整URL
  invalidateCache(url);
}

// 安全解析 JSON 响应，处理代理/网关返回非 JSON 内容的情况
async function _safeJsonParse(r) {
  const text = await r.text();
  try {
    return JSON.parse(text);
  } catch {
    throw new Error(`服务器返回非 JSON 格式: ${text.slice(0, 100)}...`);
  }
}

function _metadataOptions(options = {}) {
  if (typeof options.revision !== 'string' || !options.revision) {
    throw _createHttpError(
      '缺少已加载的设计版本，请刷新页面后重试（未提交输入不会自动保存）',
      428,
      'PRECONDITION_REQUIRED',
    );
  }
  return { ...options, withMetadata: true, headers: { ...options.headers, 'If-Match': options.revision } };
}

async function _readResponse(r, options = {}, { mutation = false } = {}) {
  try {
    if (options.responseType === 'original') {
      const sha256 = r.headers.get('X-CRF-Original-SHA256');
      if (!/^[0-9a-f]{64}$/.test(sha256 || '')) {
        throw _createHttpError('未收到原件校验信息，未下载文件', 500, 'BASELINE_INTEGRITY_FAILED');
      }
      const blob = await r.blob();
      if (!blob.size || blob.size > 64 * 1024 * 1024) {
        throw _createHttpError('原件大小无效，未下载文件', 500, 'BASELINE_INTEGRITY_FAILED');
      }
      return { blob, sha256 };
    }
    const data = r.status === 204 ? null : await _safeJsonParse(r);
    if (!options.withMetadata) {
      // F1 过渡元数据：仅随响应原样取回前后标签；缺失/不完整是“无链边”的成功业务响应，
      // 绝不报错、不补读、不重试。链路校验交给 designRevision 侧。
      if (options.withTransitionMetadata) {
        return {
          data,
          beforeRevision: r.headers.get('X-CRF-Design-Before-Revision') || null,
          revision: r.headers.get('X-CRF-Design-Revision') || null,
        };
      }
      return data;
    }
    const revision = r.headers.get('X-CRF-Design-Revision');
    if (mutation && !revision) {
      throw _createHttpError(
        '操作已提交，但未收到设计版本，请刷新后核对，勿重复提交',
        r.status,
        'REVISION_UNAVAILABLE',
      );
    }
    return { data, revision };
  } catch (error) {
    if (mutation && (options.withMetadata || options.withTransitionMetadata)) error.committed = true;
    throw error;
  }
}

// 系统完整备份整包下载：只在浏览器支持用户可写的文件流时由调用方使用。
// 上限 = 16 GiB 载荷 + 128 MiB 头部开销（与后端传输上限一致）。
export const SYSTEM_BACKUP_DOWNLOAD_CAP = 16 * 1024 ** 3 + 128 * 1024 ** 2;

// 逐块把已验证的 ZIP 流写入用户选定的可写 sink；绝不整块 blob/arrayBuffer，
// 不在 URL 里放令牌，不回落未认证的原生下载。会话变化/取消/写入失败都会中止源与 sink。
// 整个自有操作（fetch/状态/类型/长度/流复制/最终关闭）都在清理边界内：
// 任何失败都取消响应源、abort 调用方已打开的 sink，并保留原始错误，不让清理错误覆盖或产生未处理拒绝。
async function _downloadSystemBackup(url, writable, options = {}) {
  const { signal, onProgress, maxBytes = SYSTEM_BACKUP_DOWNLOAD_CAP } = options;
  const generation = getApiSessionGeneration();
  const { checkStatus, headers } = _buildRequestAuth();
  if (signal && signal.aborted) {
    if (writable && typeof writable.abort === 'function') {
      try {
        await writable.abort();
      } catch {
        /* 忽略清理失败，保留取消错误 */
      }
    }
    throw _createHttpError('下载已取消', 499, 'SYSTEM_BACKUP_DOWNLOAD_CANCELLED');
  }
  if (!writable || typeof writable.write !== 'function' || typeof writable.close !== 'function') {
    throw _createHttpError('当前浏览器不支持分块下载', 422, 'SYSTEM_BACKUP_UNSUPPORTED');
  }
  const target = apiUrl(url);
  let r = null;
  let reader = null;
  let aborted = false;
  let committed = false;
  let abortReject = null;
  const abortPromise = new Promise((_resolve, reject) => {
    abortReject = reject;
  });
  // 中止可能在最后一次竞速之后到达：先挂一个空捕获，避免未处理的拒绝。
  abortPromise.catch(() => {});

  const cancelSource = async () => {
    try {
      if (reader && typeof reader.cancel === 'function') await reader.cancel();
      else if (r && r.body && typeof r.body.cancel === 'function') await r.body.cancel();
    } catch {
      /* 源已结束或不可取消 */
    }
  };
  const abortSink = () => {
    if (aborted || committed) return;
    aborted = true;
    try {
      const pendingCancel = reader?.cancel?.();
      if (pendingCancel && typeof pendingCancel.catch === 'function') pendingCancel.catch(() => {});
    } catch {
      /* 源已结束 */
    }
    try {
      if (typeof writable.abort === 'function') {
        const pendingAbort = writable.abort();
        if (pendingAbort && typeof pendingAbort.catch === 'function') pendingAbort.catch(() => {});
      }
    } catch {
      /* sink 可能已关闭 */
    }
  };
  const cancelled = _createHttpError('下载已取消', 499, 'SYSTEM_BACKUP_DOWNLOAD_CANCELLED');
  const onAbort = () => {
    abortSink();
    abortReject(cancelled);
  };
  if (signal) signal.addEventListener('abort', onAbort, { once: true });
  try {
    r = await fetch(target, { headers, cache: 'no-store', ...(signal ? { signal } : {}) });
    await checkStatus(r);
    const contentType = r.headers.get('Content-Type') || '';
    if (!contentType.toLowerCase().includes('application/zip')) {
      throw _createHttpError('服务器未返回 ZIP 备份包，未下载文件', 422, 'SYSTEM_BACKUP_UNSUPPORTED');
    }
    const declared = Number(r.headers.get('Content-Length'));
    if (!Number.isSafeInteger(declared) || declared <= 0 || declared > maxBytes) {
      throw _createHttpError('备份包大小信息无效，未下载文件', 500, 'SYSTEM_BACKUP_INTEGRITY_FAILED');
    }
    if (!r.body || typeof r.body.getReader !== 'function') {
      throw _createHttpError('当前浏览器不支持分块下载', 422, 'SYSTEM_BACKUP_UNSUPPORTED');
    }
    reader = r.body.getReader();
    let received = 0;
    for (;;) {
      if (signal && signal.aborted) throw cancelled;
      if (getApiSessionGeneration() !== generation) {
        throw _createHttpError('登录会话已变化，下载已中止', 401, 'UNAUTHORIZED');
      }
      const { done, value } = await Promise.race([reader.read(), abortPromise]);
      if (done) break;
      if (getApiSessionGeneration() !== generation) {
        throw _createHttpError('登录会话已变化，下载已中止', 401, 'UNAUTHORIZED');
      }
      const chunk = value;
      received += chunk.byteLength;
      if (received > maxBytes) {
        throw _createHttpError('备份包超过大小上限，下载已中止', 500, 'SYSTEM_BACKUP_INTEGRITY_FAILED');
      }
      await writable.write(chunk);
      if (typeof onProgress === 'function') onProgress({ received, total: declared });
    }
    if (received !== declared) {
      throw _createHttpError('备份包大小与声明不符，未完成下载', 500, 'SYSTEM_BACKUP_INTEGRITY_FAILED');
    }
    // 关闭边界前再次确认取消与登录会话：不得把已写入内容当作成功提交。
    if (signal && signal.aborted) throw cancelled;
    if (getApiSessionGeneration() !== generation) {
      throw _createHttpError('登录会话已变化，下载已中止', 401, 'UNAUTHORIZED');
    }
    await writable.close();
    committed = true;
    return { bytesWritten: received, contentDisposition: r.headers.get('Content-Disposition') || '' };
  } catch (error) {
    abortSink();
    await cancelSource();
    throw error;
  } finally {
    if (signal) signal.removeEventListener('abort', onAbort);
    try {
      reader?.releaseLock?.();
    } catch {
      /* reader 已释放/已取消 */
    }
  }
}

// 旧方法默认仍返回业务响应体；新增方法将同一响应的 body/tag 作为一个整体返回。
export const api = {
  async get(url, options = {}) {
    const { checkStatus, headers } = _buildRequestAuth();
    const r = await fetch(apiUrl(url), {
      headers,
      ...(options.responseType === 'original' ? { cache: 'no-store' } : {}),
    });
    await checkStatus(r);
    return _readResponse(r, options);
  },

  async cachedGet(url, ttl = 30000, options = {}) {
    getApiSessionGeneration();
    const cached = _cache.get(url);
    if (cached && Date.now() - cached.ts < ttl) {
      return options.withMetadata ? { data: cached.data, revision: cached.revision } : cached.data;
    }
    let p = _pending.get(url);
    if (!p) {
      const generation = _cacheGeneration;
      const { checkStatus, headers } = _buildRequestAuth();
      p = fetch(apiUrl(url), { headers })
        .then(async (r) => {
          await checkStatus(r);
          const envelope = await _readResponse(r, { withMetadata: true });
          if (generation === _cacheGeneration) {
            _cache.set(url, { ...envelope, ts: Date.now() });
          }
          return envelope;
        })
        .finally(() => {
          // 老请求不能清掉 invalidate 后创建的新请求。
          if (_pending.get(url) === p) _pending.delete(url);
        });
      _pending.set(url, p);
    }
    const envelope = await p;
    return options.withMetadata ? envelope : envelope.data;
  },

  getWithMetadata(url) {
    return api.get(url, { withMetadata: true });
  },
  getOriginal(url) {
    return api.get(url, { responseType: 'original' });
  },
  // 备份整包流式下载：现有 JSON/原件方法一律不变；仅在浏览器支持用户可写流时由调用方使用。
  downloadSystemBackup(url, writable, options = {}) {
    return _downloadSystemBackup(url, writable, options);
  },
  cachedGetWithMetadata(url, ttl = 30000) {
    return api.cachedGet(url, ttl, { withMetadata: true });
  },
  async postWithMetadata(url, data, options = {}) {
    return api.post(url, data, _metadataOptions(options));
  },
  async putWithMetadata(url, data, options = {}) {
    return api.put(url, data, _metadataOptions(options));
  },
  async patchWithMetadata(url, data, options = {}) {
    return api.patch(url, data, _metadataOptions(options));
  },
  async delWithMetadata(url, options = {}) {
    return api.del(url, _metadataOptions(options));
  },
  // F1 过渡元数据仍可缺省；整表复制额外传入其冻结的来源标签，快捷新增保持无前置条件。
  // 显式传入 revision（包括空值）不能降级为无标签请求；不补读、不重试。
  async postWithTransitionMetadata(url, data, options = {}) {
    const supplied = Object.prototype.hasOwnProperty.call(options, 'revision') ? _metadataOptions(options) : options;
    return api.post(url, data, { ...supplied, withMetadata: false, withTransitionMetadata: true });
  },

  invalidateCache,
  clearAllCache,
  async post(url, data, options = {}) {
    _refusePausedWrite();
    const { checkStatus, headers } = _buildRequestAuth({ 'Content-Type': 'application/json', ...options.headers });
    const r = await fetch(apiUrl(url), {
      method: 'POST',
      headers,
      body: JSON.stringify(data),
    });
    await checkStatus(r);
    _autoInvalidate(url);
    return _readResponse(r, options, { mutation: true });
  },
  async put(url, data, options = {}) {
    _refusePausedWrite();
    const multipart = typeof FormData !== 'undefined' && data instanceof FormData;
    const extraHeaders = multipart
      ? { ...options.headers }
      : { 'Content-Type': 'application/json', ...options.headers };
    // multipart 的 boundary 只能由浏览器按原 FormData 生成，不能沿用 JSON Content-Type。
    if (multipart) {
      for (const key of Object.keys(extraHeaders)) {
        if (key.toLowerCase() === 'content-type') delete extraHeaders[key];
      }
    }
    const { checkStatus, headers } = _buildRequestAuth(extraHeaders);
    const r = await fetch(apiUrl(url), {
      method: 'PUT',
      headers,
      body: multipart ? data : JSON.stringify(data),
    });
    await checkStatus(r);
    _autoInvalidate(url);
    return _readResponse(r, options, { mutation: true });
  },
  async patch(url, data, options = {}) {
    _refusePausedWrite();
    const { checkStatus, headers } = _buildRequestAuth({ 'Content-Type': 'application/json', ...options.headers });
    const r = await fetch(apiUrl(url), {
      method: 'PATCH',
      headers,
      body: JSON.stringify(data),
    });
    await checkStatus(r);
    _autoInvalidate(url);
    for (const prefix of options.invalidate || []) {
      invalidateCache(prefix);
    }
    return _readResponse(r, options, { mutation: true });
  },
  async del(url, options = {}) {
    _refusePausedWrite();
    const hasData = Object.prototype.hasOwnProperty.call(options, 'data');
    const { checkStatus, headers } = _buildRequestAuth({
      ...(hasData ? { 'Content-Type': 'application/json' } : {}),
      ...options.headers,
    });
    const request = { method: 'DELETE', headers };
    if (hasData) request.body = JSON.stringify(options.data);
    const r = await fetch(apiUrl(url), request);
    await checkStatus(r);
    _autoInvalidate(url);
    if (options.withMetadata || options.withResponse) return _readResponse(r, options, { mutation: true });
  },
};

// 生成6位大写字母+数字随机后缀（36^6 ≈ 21亿种，大幅降低同秒批量碰撞概率）
function _genRandSuffix() {
  const chars = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789';
  return Array.from({ length: 6 }, () => chars.charAt(Math.floor(Math.random() * chars.length))).join('');
}

// 生成字段变量名：FIELD_YYYYMMDDHHmmss_XXXXXX
export function genFieldVarName() {
  const d = new Date();
  const p = (n) => String(n).padStart(2, '0');
  const ts = `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}${p(d.getHours())}${p(d.getMinutes())}${p(d.getSeconds())}`;
  return `FIELD_${ts}_${_genRandSuffix()}`;
}

// 生成实体默认 code：PREFIX_YYYYMMDDHHmmss_XXXXXX
export function genCode(prefix) {
  const d = new Date();
  const p = (n) => String(n).padStart(2, '0');
  const ts = `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}${p(d.getHours())}${p(d.getMinutes())}${p(d.getSeconds())}`;
  return `${prefix}_${ts}_${_genRandSuffix()}`;
}

// 截断引用列表显示
export function truncRefs(arr, max = 5, sep = '\n') {
  if (arr.length <= max) return arr.join(sep);
  return arr.slice(0, max).join(sep) + sep + `...等共${arr.length}条`;
}

// 通用全选/取消全选工具函数
export function toggleSelectAll(listRef, selectedRef, keyFn) {
  const list = listRef.value || [];
  if (list.length === 0) {
    selectedRef.value = [];
    return;
  }

  const targetKeys = list.map(keyFn);
  const currentSelected = selectedRef.value || [];
  // 类型安全比较：统一转字符串避免 number/string 不匹配
  const selectedStrs = new Set(currentSelected.map(String));
  const isAllSelected = targetKeys.every((k) => selectedStrs.has(String(k)));

  // 强制替换为新数组引用，确保 Vue 响应式检测到变化
  selectedRef.value = isAllSelected ? [] : [...targetKeys];
}
