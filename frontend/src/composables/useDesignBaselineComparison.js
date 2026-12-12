import { computed, onScopeDispose, ref, watch } from 'vue';
import { ElMessage } from 'element-plus';
import { api, getApiSessionGeneration } from './useApi.js';

export const HISTORY_ORIGIN_LABELS = Object.freeze({
  manual: '手动',
  scheduled: '定时',
  restore_protection: '恢复前保护',
});

export function historyCapabilityLabel(record) {
  if (record.kind === 'formal_pair') return '正式双原件';
  if (record.kind === 'data_only') return '仅设计数据';
  return '未知记录类型';
}

// 快速记录的标签是固定文字，名称里加上采集序号才能区分。
export function historyRecordName(record) {
  return record.kind === 'data_only' ? `${record.label} #${record.capture_seq}` : record.label;
}

export function historyRecordOptionLabel(record) {
  return `${historyRecordName(record)} · ${historyCapabilityLabel(record)} · ${record.created_at}`;
}

const HISTORY_KINDS = ['formal_pair', 'data_only'];
const isFormalPair = (beforeKind, afterKind) => beforeKind === 'formal_pair' && afterKind === 'formal_pair';

const GLOBAL_GROUPS = [
  ['project', '项目'],
  ['visit', '访视'],
  ['library', '字段库、字典与单位'],
  ['delivery', '交付文件'],
];

// 差异类别：比较筛选和差异明细共用同一份标签。
export const COMPARISON_CATEGORIES = Object.freeze([
  ['semantic', '设计语义'],
  ['layout', '版式'],
  ['order', '顺序'],
  ['delivery', '交付文件'],
]);

// 差异计数（总数之外的各项）：留档比较和恢复预览共用；计数单位是差异项，不是对象数。
export const COMPARISON_COUNT_LABELS = Object.freeze({
  added: '新增',
  removed: '移除',
  changed: '属性变化',
  moved: '移动',
  semantic: '设计语义',
  layout: '版式',
  order: '顺序',
  delivery: '交付文件',
  uncertain: '身份待核对',
});

export function comparisonCountText(counts) {
  return Object.entries(COMPARISON_COUNT_LABELS)
    .map(([key, label]) => `${label} ${counts[key]}`)
    .join('；');
}

export function formatComparisonValue(value, present) {
  if (!present) return '（不存在）';
  if (typeof value === 'string') return value || '""';
  return JSON.stringify(value, null, 2);
}

// A change has one detail location; other affected forms link to that detail.
export function comparisonGroups(result) {
  if (!result) return [];
  const byId = new Map(result.changes.map((change) => [change.id, change]));
  const shown = new Set();
  const groups = GLOBAL_GROUPS.map(([key, label]) => {
    const changes = result.changes.filter((change) => change.section === key);
    changes.forEach((change) => shown.add(change.id));
    return { key, label, changes, references: [] };
  });
  for (const form of result.forms) {
    const changes = [];
    const references = [];
    for (const id of new Set(form.change_ids)) {
      const change = byId.get(id);
      if (shown.has(id)) references.push(change);
      else {
        changes.push(change);
        shown.add(id);
      }
    }
    groups.push({
      key: `form-${form.id}`,
      label: `表单：${form.name}${form.code ? `（${form.code}）` : ''}`,
      changes,
      references,
    });
  }
  return groups;
}

export function useDesignBaselineComparison(
  { projectId, active, rows, page, contextVersion = ref(0) },
  onAccessLost = () => {},
) {
  const before = ref(null);
  const after = ref(null);
  const formId = ref('');
  const category = ref('');
  const forms = ref([]);
  const result = ref(null);
  const loading = ref(false);
  const downloading = ref(false);
  const reportSha256 = ref('');
  const error = ref('');
  const blocked = ref(false);
  let lifetime = 0;
  let generation = 0;
  let disposed = false;
  let session = getApiSessionGeneration();

  const recordOptions = computed(() => {
    if (!active.value || !projectId.value || blocked.value) return [];
    const records = [...rows.value, before.value, after.value].filter((row) => HISTORY_KINDS.includes(row?.kind));
    return [...new Map(records.map((row) => [row.id, row])).values()];
  });
  const selection = (target) =>
    computed({
      get: () => target.value?.id || '',
      set: (id) => {
        target.value = recordOptions.value.find((row) => row.id === id) || null;
      },
    });
  const beforeId = selection(before);
  const afterId = selection(after);
  const canCompare = computed(
    () =>
      !blocked.value &&
      active.value &&
      Number.isSafeInteger(projectId.value) &&
      projectId.value > 0 &&
      Boolean(before.value && after.value && before.value.id !== after.value.id),
  );
  const groups = computed(() => comparisonGroups(result.value));
  // Word 修订摘要只为两条正式留档生成；含快速记录的结果不提供。
  const reportAvailable = computed(() => isFormalPair(result.value?.before.kind, result.value?.after.kind));
  // 比较结果不含采集序号。改选会同步清空结果，所以结果显示期间所选记录不变，两侧名称取自所选记录。
  const resultNames = computed(
    () => result.value && { before: historyRecordName(before.value), after: historyRecordName(after.value) },
  );

  function clearResult() {
    generation += 1;
    result.value = null;
    loading.value = false;
    downloading.value = false;
    reportSha256.value = '';
    error.value = '';
  }

  function clearPair() {
    clearResult();
    formId.value = '';
    category.value = '';
    forms.value = [];
  }

  function resetContext() {
    lifetime += 1;
    before.value = null;
    after.value = null;
    clearPair();
  }

  function currentSession() {
    const latest = getApiSessionGeneration();
    if (!disposed && latest !== session) {
      session = latest;
      resetContext();
      blocked.value = true;
    }
    return latest;
  }

  function stamp() {
    return { lifetime, generation, projectId: projectId.value, session };
  }

  function current(scope) {
    if (disposed) return false;
    return (
      scope.session === currentSession() &&
      active.value &&
      scope.lifetime === lifetime &&
      scope.generation === generation &&
      scope.projectId === projectId.value
    );
  }

  function reportFailure(failure, prefix) {
    if (failure?.status === 401 || failure?.status === 403) {
      resetContext();
      blocked.value = true;
      onAccessLost();
    } else if (failure?.status === 404) {
      resetContext();
    }
    error.value = prefix + (failure?.message || '请求失败');
    ElMessage.error(error.value);
  }

  function requestScope() {
    return {
      ...stamp(),
      beforeId: before.value.id,
      afterId: after.value.id,
      beforeKind: before.value.kind,
      afterKind: after.value.kind,
      filters: {
        form_id: formId.value === '' || formId.value == null ? null : formId.value,
        category: category.value || null,
      },
    };
  }

  function query(scope) {
    const params = new URLSearchParams({ before_id: scope.beforeId, after_id: scope.afterId });
    if (scope.filters.form_id !== null) params.set('form_id', scope.filters.form_id);
    if (scope.filters.category !== null) params.set('category', scope.filters.category);
    return params;
  }

  function validateResult(value, scope) {
    if (
      value?.contract_version !== 1 ||
      value.project_id !== scope.projectId ||
      value.before?.id !== scope.beforeId ||
      value.after?.id !== scope.afterId ||
      value.before?.kind !== scope.beforeKind ||
      value.after?.kind !== scope.afterKind ||
      value.filters?.form_id !== scope.filters.form_id ||
      value.filters?.category !== scope.filters.category ||
      !/^[a-f0-9]{64}$/.test(value.result_hash || '')
    ) {
      throw new Error('比较结果与当前选择不一致，请重新比较');
    }
  }

  async function compare() {
    if (disposed) return;
    currentSession();
    if (!canCompare.value || loading.value) return;
    clearResult();
    const scope = requestScope();
    loading.value = true;
    try {
      // 两条正式留档沿用正式比较；任一侧是快速记录时改用组合历史比较。
      const resource = isFormalPair(scope.beforeKind, scope.afterKind) ? 'design-baselines' : 'design-history';
      const value = await api.get(`/api/admin/projects/${scope.projectId}/${resource}/comparison?${query(scope)}`);
      if (!current(scope)) return;
      validateResult(value, scope);
      result.value = value;
      forms.value = value.forms;
    } catch (failure) {
      if (current(scope)) reportFailure(failure, '比较失败：');
    } finally {
      if (current(scope)) loading.value = false;
    }
  }

  async function downloadReport() {
    if (disposed) return;
    currentSession();
    if (!canCompare.value || !result.value || !reportAvailable.value || downloading.value) return;
    const scope = requestScope();
    const displayed = result.value;
    const params = query(scope);
    params.set('result_hash', displayed.result_hash);
    downloading.value = true;
    error.value = '';
    try {
      const report = await api.getOriginal(
        `/api/admin/projects/${scope.projectId}/design-baselines/comparison/report?${params}`,
      );
      if (!current(scope) || result.value !== displayed) return;
      const url = URL.createObjectURL(report.blob);
      try {
        const anchor = document.createElement('a');
        anchor.href = url;
        anchor.download = 'design-baseline-comparison.docx';
        anchor.click();
        reportSha256.value = report.sha256;
      } finally {
        URL.revokeObjectURL(url);
      }
    } catch (failure) {
      if (current(scope)) reportFailure(failure, '修订摘要下载失败：');
    } finally {
      if (current(scope)) downloading.value = false;
    }
  }

  watch([before, after], clearPair, { flush: 'sync' });
  watch([formId, category], clearResult, { flush: 'sync' });
  watch(
    [projectId, active, contextVersion],
    () => {
      resetContext();
      session = getApiSessionGeneration();
      blocked.value = false;
    },
    { flush: 'sync' },
  );
  watch([rows, page], ([nextRows, nextPage], [previousRows, previousPage]) => {
    if (nextPage !== previousPage) return;
    const missing = (record) =>
      record && previousRows.some((row) => row.id === record.id) && !nextRows.some((row) => row.id === record.id);
    const missingBefore = missing(before.value);
    const missingAfter = missing(after.value);
    if (missingBefore) before.value = null;
    if (missingAfter) after.value = null;
    if (missingBefore || missingAfter) error.value = '留档列表已变化，请重新选择已离开当前页的记录。';
  });
  const authChanged = (event) => {
    if (event.type === 'storage' && event.key !== null && event.key !== 'crf_token') return;
    resetContext();
    blocked.value = true;
    session = getApiSessionGeneration();
  };
  window.addEventListener('crf:auth-expired', authChanged);
  window.addEventListener('storage', authChanged);
  onScopeDispose(() => {
    disposed = true;
    resetContext();
    window.removeEventListener('crf:auth-expired', authChanged);
    window.removeEventListener('storage', authChanged);
  });

  return {
    beforeId,
    afterId,
    formId,
    category,
    forms,
    recordOptions,
    canCompare,
    groups,
    result,
    resultNames,
    reportAvailable,
    loading,
    downloading,
    reportSha256,
    error,
    compare,
    downloadReport,
  };
}
