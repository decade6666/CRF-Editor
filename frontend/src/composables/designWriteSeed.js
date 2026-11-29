import { onScopeDispose, watch } from 'vue';
import { getApiSessionGeneration } from './useApi.js';
import { assertSameProjectDesignIdentity, cloneDesignState, designStateError } from './designRevision.js';

// 只属于这份读取结果的非序列化标记：父列表替换不会给旧行/选中项/编辑种子换上新标签。
const RESPONSE_REVISION = Symbol('response-design-revision');

export function seedDesignData(data, revision) {
  const copy = cloneDesignState(data);
  function bind(value) {
    if (!value || typeof value !== 'object') return;
    Object.defineProperty(value, RESPONSE_REVISION, { value: revision });
    Object.values(value).forEach(bind);
  }
  bind(copy);
  return copy;
}

export function designSeedRevision(value) {
  return value?.[RESPONSE_REVISION] ?? null;
}

export function requireMatchingDesignSeeds(...values) {
  const revisions = values.map(designSeedRevision);
  if (!revisions.length || revisions.some((revision) => typeof revision !== 'string' || !revision)) {
    throw designStateError(
      'PRECONDITION_REQUIRED',
      '页面缺少已加载的设计状态，当前输入已保留；请明确重新载入后重试',
      { status: 428 },
    );
  }
  revisions.slice(1).forEach((revision) => assertSameProjectDesignIdentity(revisions[0], revision));
  return revisions[0];
}

export function designOrderFailureMessage(error, fallback = '排序保存失败，已恢复') {
  if (!['STALE_STATE', 'TARGET_CHANGED', 'PRECONDITION_REQUIRED'].includes(error?.code)) return fallback;
  return `${error.message || '页面设计状态无法验证'}；项目可能已恢复或替换，本次排序未保存，请保留输入后明确重新载入。`;
}

// 每个组件独立的项目/鉴权/卸载票据；同步观察确保 A→B→A 不会复活旧命令。
// 必须先于宿主的同步项目 watcher 注册，以便后者只捕获迁移后的票据。
export function useDesignWriteContext(getProjectId) {
  let ticket = 0;
  let disposed = false;
  watch(getProjectId, () => { ticket += 1; }, { flush: 'sync' });
  onScopeDispose(() => { disposed = true; });
  return (targetCurrent = () => true) => {
    const projectId = getProjectId();
    const generation = ticket;
    const auth = getApiSessionGeneration();
    const isOwned = () => !disposed && ticket === generation && getProjectId() === projectId;
    return {
      projectId,
      isOwned,
      isCurrent: () => isOwned() && getApiSessionGeneration() === auth && targetCurrent(),
    };
  };
}
