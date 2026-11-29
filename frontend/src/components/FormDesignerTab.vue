<script setup>
import {
  ref,
  reactive,
  computed,
  watch,
  onMounted,
  onBeforeUnmount,
  onBeforeUpdate,
  onScopeDispose,
  nextTick,
  inject,
  defineExpose,
} from 'vue';
import { ElMessage, ElMessageBox } from 'element-plus';
import {
  Check,
  Delete,
  DocumentAdd,
  DocumentCopy,
  EditPen,
  Grid,
  InfoFilled,
  Memo,
  Plus,
  RefreshLeft,
  RefreshRight,
  Search,
} from '@element-plus/icons-vue';
import { api, genCode, genFieldVarName, getApiSessionGeneration, truncRefs } from '../composables/useApi';
import {
  advanceOwnSnapshot,
  cloneDesignState,
  createOwnDesignChain,
  provenOwnCandidate,
  recordOwnTransition,
  upgradeOwnBaseline,
} from '../composables/designRevision.js';
import { isDesignCancellation } from '../composables/designConflictDialog.js';
import { designSeedRevision, seedDesignData } from '../composables/designWriteSeed.js';
import { readProjectDesign, useDesignEditorSession } from '../composables/useDesignEditorSession.js';
import { countDistinctForms, formatFieldImpactMessage } from '../composables/fieldReferenceImpact';
import {
  buildPartialDeleteMessage,
  confirmReferenceAwareBatchDelete,
  showReferenceBlockedAlert,
} from '../composables/referenceDeleteGuard';
import { useSortableTable } from '../composables/useSortableTable';
import { rankFuzzyMatches } from '../composables/searchRanking';
import { editedOidLengthError, isValidOptionalOid, isValidRequiredOid, oidMaxLength, OID_ERROR, toUpperAsciiOid } from '../composables/oidValidation';
import {
  buildFieldDefinitionCreatePayload,
  isLabelFieldDefinition,
  isVisibleInFieldLibrary,
} from '../composables/fieldDefinitionVisibility';
import { migrateLegacyColumnWidthKey, useColumnResize } from '../composables/useColumnResize';
import { usePaneSplit } from '../composables/usePaneSplit';
import { useDesignerHistory } from '../composables/useDesignerHistory';
import CodelistQuickEditDialog from './CodelistQuickEditDialog.vue';
import DesignerWordPreview from './DesignerWordPreview.vue';
import {
  buildTableInstanceId,
  useRowResize,
} from '../composables/useRowResize';
import {
  ANNOTATION_FORM_KEY,
  buildAnnotationStyle,
  hasAnnotationOverride,
  normalizeAnnotationPositions,
  readAnnotationDelta01Cm,
} from '../composables/acrfAnnotationGeometry.js';
import { useAcrfAnnotationDrag } from '../composables/useAcrfAnnotationDrag.js';
import { DATE_FORMAT_OPTIONS, DEFAULT_DATE_FORMATS } from '../composables/dateFormatOptions.js';
import {
  renderCtrlTextHtml,
  isChoiceField,
  isDefaultValueSupported,
  normalizeDefaultValue,
  planInlineColumnFractions,
  planNormalColumnFractions,
  planUnifiedColumnFractions,
  computeFillLineCharCount,
} from '../composables/useCRFRenderer';
import {
  applyLabelOidTransition,
  buildBindingProfileCommand,
  buildDefinitionPayload,
  DEFINITION_PAYLOAD_KEYS,
  buildFieldProfileCommand,
  buildFieldPropReplayCommand,
  buildDeleteProfileCommand,
  buildFormPropState,
  buildInstanceOnlyProfileCommand,
  buildLabelOidSession,
  ensureLabelVariableName,
  normalizeDateFormat,
  normalizeDefinitionPayload,
  normalizeHexColorInput,
  resolveLabelOidSeedDefinition,
  resolveSharedWriteTarget,
  sameFormPropState,
  syncFieldTypeSpecificProps,
  withLabelOidSeed,
} from '../composables/formDesignerPropertyEditor';
import {
  buildAutocompleteCandidates,
  buildCopyVariableName,
  CANDIDATE_STATE_ADDED,
  CANDIDATE_STATE_CURRENT,
  findOidConflict,
  hydrateEditorFromCandidate,
} from '../composables/fieldDefinitionAutocomplete';
import {
  INLINE_TABLE_LIMIT_MESSAGE,
  buildFormDesignerRenderGroups,
  buildFormDesignerUnifiedSegments,
  countInlineTableBlocks,
  getFormFieldDisplayLabel,
  getFormFieldListLabel,
  getFormFieldTextColorStyle,
  isInlineTableCountAllowed,
} from '../composables/formFieldPresentation';
import { buildPreviewGroupViewModels } from '../composables/formDesignerPreviewModel';
import { confirmDelete } from '../composables/projectDeleteConfirmation';
import { useOrdinalQuickEdit } from '../composables/useOrdinalQuickEdit';
import { resolveNormalTableAvailableCm } from '../composables/visitPreviewLandscape';
import {
  computeMergeSpans,
  computeLabelValueSpans,
  getScopedDefaultValue,
  createPreviewCellRenderers,
} from '../composables/previewCellRender';
import { buildFieldTypeOptions, isMultiselectFieldType, allowsMultiselect } from '../composables/fieldTypeAvailability';
import { summarizeDesignNotes, normalizeDesignNotesTooltip } from '../composables/designNotesSummary';
import DesignNotesDialog from './DesignNotesDialog.vue';

const props = defineProps({ projectId: { type: Number, required: true } });
const emit = defineEmits(['import-template', 'open-template-field-search']);
const refreshKey = inject('refreshKey', ref(0));
const editMode = inject('editMode', ref(false));
const projectDbType = inject('projectDbType', ref('其他'));
const VIEW_MODE_STORAGE_KEY = 'crf_view_mode';

function normalizeStoredViewMode(value) {
  return value === 'aCRF' ? 'aCRF' : 'eCRF';
}

function readStoredViewMode() {
  if (typeof window === 'undefined' || !window.localStorage) return 'eCRF';
  try {
    return normalizeStoredViewMode(window.localStorage.getItem(VIEW_MODE_STORAGE_KEY));
  } catch {
    return 'eCRF';
  }
}

function writeStoredViewMode(mode) {
  const normalizedMode = normalizeStoredViewMode(mode);
  if (typeof window === 'undefined' || !window.localStorage) return normalizedMode;
  try {
    window.localStorage.setItem(VIEW_MODE_STORAGE_KEY, normalizedMode);
  } catch {
    /* ignore localStorage errors */
  }
  return normalizedMode;
}

function resolveInitialViewMode(isEditModeEnabled, storedValue) {
  if (!isEditModeEnabled) return 'eCRF';
  return normalizeStoredViewMode(storedValue);
}

function getFieldOidAnnotationText(formField) {
  if (formField?.field_definition?.field_type === '标签') return '';
  const value = String(formField?.field_definition?.variable_name ?? '').trim();
  return value || '';
}

function getFormDomainAnnotationText(form) {
  const value = String(form?.domain ?? '').trim();
  return value || '';
}

// 核心数据
const forms = ref([]);
const searchForm = ref('');
// 全量有序表单列表（不受左侧 searchForm 过滤）；全屏设计器下拉切换必须用此列表，避免搜索态漏项。
const orderedForms = computed(() =>
  [...forms.value].sort((a, b) => {
    const orderA = a?.order_index ?? Number.MAX_SAFE_INTEGER;
    const orderB = b?.order_index ?? Number.MAX_SAFE_INTEGER;
    if (orderA !== orderB) return orderA - orderB;
    return (a?.id ?? 0) - (b?.id ?? 0);
  }),
);
const filteredForms = computed(() =>
  rankFuzzyMatches(orderedForms.value, searchForm.value, (item) => Object.values(item)),
);
const selectedForm = ref(null);
const fieldDefs = ref([]);
const formFields = ref([]);
const codelists = ref([]);
const units = ref([]);
const designerAuxiliaryLoaded = ref(false);
const designerAuxiliaryLoading = ref(false);
const designerAuxiliaryLoadError = ref('');
const selectedIds = ref([]);
const showAddForm = ref(false);
const showEditForm = ref(false);
const showDesigner = ref(false);
const newFormName = ref('');
const newFormCode = ref('');
const newFormDomain = ref('');
// 赛美斯 OID 长度限制基线：新建弹窗打开时生成的表单 OID / 编辑弹窗打开时的原表单 OID
const newFormBaselineCode = ref('');
const editFormName = ref('');
const editFormCode = ref('');
const editFormDomain = ref('');
const editFormPaperOrientation = ref('auto');
const editFormTarget = ref(null);
const editFormBaselineCode = ref('');
// 全屏设计器右侧「表单属性」编辑缓冲（与左侧弹窗 editForm* 双入口；显式保存，镜像字段属性脏态模式）
const editFormProp = reactive({ name: '', code: '', domain: '', paper_orientation: 'auto' });
const formPropBaseline = ref(null);
const isSavingFormProp = ref(false);
const dragSrcId = ref(null);
const dragOverIdx = ref(null);
const isReordering = ref(false);
const fieldMembershipMutationCount = ref(0);
const deletingFieldIds = ref(new Set());
const copyingFieldIds = ref(new Set());
const viewMode = ref(resolveInitialViewMode(editMode.value, readStoredViewMode()));
const designerHistory = useDesignerHistory();
let formFieldsLoadSession = 0;
let formSelectionSession = 0;
let formSelectionAttempt = 0;
let designerAuxiliaryLoadSession = 0;
// F1-R3：项目列表结果生命周期票据。项目 watcher 在一切 await 之前递增；A→B→A 回到同一项目
// 也是新会话，旧的复制/列表结果回调不得再安装或反馈。普通表单切换不递增（不影响列表结果）。
let designerProjectTicket = 0;
const designSession = useDesignEditorSession({
  getProjectId: () => props.projectId,
  getContext: () => formSelectionSession,
});
const formsDesignSnapshot = ref(null);
let fieldsDesignSnapshot = null;
let formPropDesignBaseline = null;
let editFormDesignBaseline = null;
let newFormDesignBaseline = null;
let fieldPropDesignBaseline = null;
let quickEditDesignBaseline = null;
let draftDesignBaseline = null;
let historyDesignBaseline = null;
let committedHistoryRevision = null;
const ownDesignChain = createOwnDesignChain();
// R2：本页最近一次被接受的写入标签。备注审阅后的一致重读在途时，任何更快的本页写入
// 都会推进该标签；落地候选若已被沿链超越，则整体放弃安装（旧候选不得回退新状态）。
let latestOwnAcceptedRevision = null;

// 本页自己已被接受的写入：记入写入链，并把恰好停在该写入依据版本上的已加载快照按精确效果推进。
function acceptOwnDesignWrite(accepted, command) {
  ownDesignChain.record(accepted.baselineRevision, accepted.revision);
  latestOwnAcceptedRevision = accepted.revision;
  fieldsDesignSnapshot = advanceOwnSnapshot(fieldsDesignSnapshot, accepted, command);
  formsDesignSnapshot.value = advanceOwnSnapshot(formsDesignSnapshot.value, accepted, command);
}
// 编辑器/历史冻结的旧基线只在本页写入链可达时换成本页最新精确快照；外部变化不可达，仍走审阅。
function latestOwnBaseline(baseline, needsFields = false) {
  const candidates = needsFields ? [fieldsDesignSnapshot] : [fieldsDesignSnapshot, formsDesignSnapshot.value];
  return upgradeOwnBaseline(baseline, candidates, ownDesignChain);
}

// 写入默认使用实际加载的快照；打开中的编辑缓冲会显式传其冻结基线。
// 历史的版本只由本次成功命令推进，普通列表刷新不会让旧撤销自动获得新版本。
async function protectedWrite(method, url, body, options = {}) {
  const isFieldCommand = url.includes('/form-fields/') || /\/forms\/\d+\/(?:fields|field-profile)/.test(url);
  const historyBusy = designerHistory.busy.value;
  const baseline = latestOwnBaseline(
    options.baseline ||
      (historyBusy ? historyDesignBaseline : isFieldCommand ? fieldsDesignSnapshot : formsDesignSnapshot.value),
    isFieldCommand || historyBusy,
  );
  const historyContext = captureDesignerHistoryContext();
  const result = await designSession.write(method, url, body, {
    ...options,
    baseline,
    history: historyBusy,
    onAccepted: (accepted) => {
      acceptOwnDesignWrite(accepted, { method, url, body });
      if (historyContext && isCurrentDesignerHistoryContext(historyContext)) {
        if (options.historyContext) options.historyContext.receipt = accepted;
        if (designerHistory.busy.value) {
          committedHistoryRevision = accepted.revision;
          historyDesignBaseline = { data: null, revision: accepted.revision };
        }
      }
      options.onAccepted?.(accepted);
    },
  });
  return result;
}
const protectedApi = {
  post: (url, body, options) => protectedWrite('post', url, body, options),
  put: (url, body, options) => protectedWrite('put', url, body, options),
  del: (url, options) => protectedWrite('del', url, undefined, options),
};

// F1 过渡连续性：快捷新增字典/单位、整表复制这类「仅失效」写入被服务器证明（前标签→后标签）后，
// 只有完整一致读恰好停在已确认的后标签、且旧宿主标签沿本页写入链可达时才安装候选并推进快照；
// 否则保留旧画布/快照（下一次受保护写入照常审阅），并把「已保存但检测到外部变化」如实报告。
// 草稿、草稿保存、历史回放、拖动排序期间一律不安装；失败不回滚已提交的业务写入，也绝不重试。
const SAVED_BUT_FOREIGN_MESSAGE = '操作已保存，但检测到其他最新修改；保存前请先核对最新内容';
// 硬忙：进行中的草稿保存/历史回放/拖动排序期间一律不安装候选、不推进快照。
// 仅打开本地草稿（hasDraft）不是硬忙：快照/基线安装不触碰 formFields（草稿行是纯本地状态），
// 因此快捷新增/整表复制仍可记录已证明的过渡边并推进基线，草稿保存不必多付一次假审阅。
function designerHardBusy() {
  return savingDraft.value || designerHistory.busy.value || isReordering.value;
}
function syncSelectionAfterFormsRefresh() {
  const selectedFormId = selectedForm.value?.id ?? null;
  if (selectedFormId == null || !selectedForm.value) return;
  const refreshed = forms.value.find((item) => item.id === selectedFormId) || null;
  if (refreshed) {
    Object.assign(selectedForm.value, refreshed);
    forms.value = forms.value.map((item) => (item.id === selectedFormId ? selectedForm.value : item));
  }
}
// R2：一次采纳固定其发起时的项目/表单/选择会话/鉴权会话。响应式参数（默认值）在调用点
// 求值，但发起更早的调用方必须显式传入捕获值；每个 await 之后重查，上下文一变即静默放弃
// UI 应用（已提交的业务写入不回滚，原项目缓存照常失效）。此外候选重读若落后于本页已被
// 其他自己的写入推进的快照（写入链可达），一律不安装——宁可放弃候选也不回退快照。
// CL-2：codelistAddPolicy（仅字典快捷新增回调启用）把候选读失败原样上抛、把外部间隙提示
// 延迟为 foreign 标记交给调用方统一收口，返回 { adopted, foreign }；默认路径保持原有
// toast+null 行为，单位快增/整表复制等其他调用方不受影响。
async function adoptOwnTransition(
  transition,
  { formId = selectedForm.value?.id ?? null, selectionSession = formSelectionSession, isCurrent = () => true, codelistAddPolicy = false } = {},
) {
  const projectId = props.projectId;
  const policyResult = (adopted, foreign = false) => (codelistAddPolicy ? { adopted, foreign } : adopted);
  if (!isCurrent() || !transition?.revision) return policyResult(null);
  if (designerHardBusy()) return policyResult(null);
  if (!recordOwnTransition(ownDesignChain, projectId, transition)) return policyResult(null);
  const authGeneration = getApiSessionGeneration();
  const operationCurrent = () =>
    !designerDisposed &&
    isCurrent() &&
    props.projectId === projectId &&
    (selectedForm.value?.id ?? null) === (formId ?? null) &&
    formSelectionSession === selectionSession &&
    getApiSessionGeneration() === authGeneration &&
    !designerHardBusy();
  const previousRevision = (fieldsDesignSnapshot || formsDesignSnapshot.value)?.revision ?? null;
  if (!provenOwnCandidate(ownDesignChain, { fromRevision: previousRevision, candidateRevision: transition.revision })) {
    // 旧宿主标签与本页写入链不连通：存在未知的外部间隙，如实报告（保守审阅）。
    if (!codelistAddPolicy) ElMessage.warning(SAVED_BUT_FOREIGN_MESSAGE);
    return policyResult(null, true);
  }
  try {
    const snapshot = await readProjectDesign(projectId, {
      formId,
      auxiliary: designerAuxiliaryLoaded.value,
      cached: false,
      isCurrent: operationCurrent,
    });
    if (!operationCurrent()) return policyResult(null);
    if (snapshot.revision !== transition.revision) {
      // 只有「重读停在了别的标签」才是外部插队；自己的更新写入抢先（写入链可达）或上下文
      // 切换一律静默放弃，不误报“检测到其他最新修改”。
      const currentRevision = (fieldsDesignSnapshot || formsDesignSnapshot.value)?.revision ?? null;
      if (!currentRevision || !ownDesignChain.reaches(snapshot.revision, currentRevision)) {
        if (!codelistAddPolicy) ElMessage.warning(SAVED_BUT_FOREIGN_MESSAGE);
        return policyResult(null, true);
      }
      return policyResult(null);
    }
    const currentRevision = (fieldsDesignSnapshot || formsDesignSnapshot.value)?.revision ?? null;
    // 过期候选不得回退已被自己更新写入推进的快照（写入链从候选可达当前快照 = 已被超越）。
    if (
      currentRevision &&
      currentRevision !== snapshot.revision &&
      !ownDesignChain.reaches(currentRevision, snapshot.revision)
    ) {
      return policyResult(null);
    }
    // 字段与表单列表可能停在不同标签；一个投影的证明不能给另一个旧投影换标签。
    const followsOwnChain = (previous) =>
      provenOwnCandidate(ownDesignChain, {
        fromRevision: previous?.revision ?? null,
        candidateRevision: snapshot.revision,
      });
    const advancesFields = snapshot.data.fields && followsOwnChain(fieldsDesignSnapshot);
    const advancesForms = snapshot.data.forms && followsOwnChain(formsDesignSnapshot.value);
    if (advancesFields) fieldsDesignSnapshot = cloneDesignState(snapshot);
    if (advancesForms) formsDesignSnapshot.value = cloneDesignState(snapshot);
    if (advancesFields || advancesForms) designSession.acceptLoaded(snapshot);
    return policyResult(snapshot);
  } catch (error) {
    if (codelistAddPolicy) throw error;
    if (!isDesignCancellation(error)) ElMessage.error(`刷新最新设计失败：${error.message}`);
    return null;
  }
}

writeStoredViewMode(viewMode.value);

// 新增字段与普通字段复制使用本地草稿：先在设计器中编辑，保存才 POST 建定义+建实例。
// 草稿带完整本地 field_definition，预览/渲染按本地数据工作，仅在发起网络请求处按草稿短路。
const DRAFT_FIELD_ID = '__draft__';
const savingDraft = ref(false);
function isDraftField(ff) {
  return ff?.__draft === true || ff?.id === DRAFT_FIELD_ID;
}
const hasDraft = computed(() => formFields.value.some(isDraftField));

function invalidateFormSelectionSession() {
  formSelectionSession += 1;
  formSelectionAttempt += 1;
}

function isFormSelectionAttemptCurrent(selectionAttempt, selectionSession, projectId) {
  return (
    selectionAttempt === formSelectionAttempt &&
    selectionSession === formSelectionSession &&
    projectId === props.projectId
  );
}

function captureDesignerHistoryContext(formId = selectedForm.value?.id ?? null) {
  return formId == null ? null : { formId, sessionId: formSelectionSession };
}

function isCurrentDesignerHistoryContext(context) {
  return Boolean(
    context &&
      context.sessionId === formSelectionSession &&
      context.formId === (selectedForm.value?.id ?? null),
  );
}

function recordDesignerHistory(context, entry) {
  if (!isCurrentDesignerHistoryContext(context)) return false;
  const recorded = designerHistory.record(entry);
  if (recorded && context.receipt) {
    committedHistoryRevision = context.receipt.revision;
    historyDesignBaseline =
      fieldsDesignSnapshot?.revision === committedHistoryRevision
        ? cloneDesignState(fieldsDesignSnapshot)
        : { data: null, revision: committedHistoryRevision };
  }
  return recorded;
}

function isFieldMembershipBusy() {
  return fieldMembershipMutationCount.value > 0;
}

function beginFieldMembershipMutation() {
  fieldMembershipMutationCount.value += 1;
}

function endFieldMembershipMutation() {
  fieldMembershipMutationCount.value = Math.max(0, fieldMembershipMutationCount.value - 1);
}

// 数据加载
async function loadForms() {
  const projectId = props.projectId;
  const snapshot = await readProjectDesign(projectId, { isCurrent: () => props.projectId === projectId });
  forms.value = snapshot.data.forms;
  formsDesignSnapshot.value = cloneDesignState(snapshot);
  designSession.acceptLoaded(snapshot);
}
async function reloadForms() {
  const selectedFormId = selectedForm.value?.id ?? null;
  api.invalidateCache(`/api/projects/${props.projectId}/forms`);
  await loadForms();
  if (selectedFormId == null) return;
  if ((selectedForm.value?.id ?? null) !== selectedFormId) return;
  const refreshedSelectedForm = forms.value.find((f) => f.id === selectedFormId) || null;
  if (refreshedSelectedForm) {
    Object.assign(selectedForm.value, refreshedSelectedForm);
    forms.value = forms.value.map((f) => (f.id === selectedFormId ? selectedForm.value : f));
    return;
  }
  invalidateFormSelectionSession();
  selectedForm.value = null;
  formFields.value = [];
  selectedIds.value = [];
}

function mergeFormIntoState(updatedForm) {
  if (!updatedForm?.id) return null;
  const currentForm =
    forms.value.find((item) => item.id === updatedForm.id) ||
    (selectedForm.value?.id === updatedForm.id ? selectedForm.value : null) ||
    {};
  const nextForm = { ...currentForm, ...updatedForm };
  if (forms.value.some((item) => item.id === updatedForm.id)) {
    forms.value = forms.value.map((item) => (item.id === updatedForm.id ? nextForm : item));
  } else {
    forms.value = [...forms.value, nextForm];
  }
  if (selectedForm.value?.id === updatedForm.id && selectedForm.value) {
    Object.assign(selectedForm.value, nextForm);
  }
  return nextForm;
}

function getFormStateById(formId = selectedForm.value?.id ?? null) {
  if (formId == null) return null;
  if (selectedForm.value?.id === formId) return selectedForm.value;
  return forms.value.find((item) => item.id === formId) || null;
}

function getFormAnnotationPositions(formId = selectedForm.value?.id ?? null) {
  return normalizeAnnotationPositions(getFormStateById(formId)?.annotation_positions);
}

function applyFormAnnotationPositions(formId, annotationPositions) {
  if (formId == null) return;
  const normalized = normalizeAnnotationPositions(annotationPositions);
  mergeFormIntoState({
    id: formId,
    annotation_positions: Object.keys(normalized).length > 0 ? normalized : null,
  });
}

async function loadFieldDefs(projectId = props.projectId) {
  const loadedFieldDefs = await api.cachedGet(`/api/projects/${projectId}/field-definitions`);
  if (projectId !== props.projectId) return false;
  fieldDefs.value = loadedFieldDefs;
  return true;
}
async function loadCodelists(projectId = props.projectId, isCurrent = null) {
  const loadedCodelists = await api.cachedGetWithMetadata(`/api/projects/${projectId}/codelists`);
  if (projectId !== props.projectId || (isCurrent && !isCurrent())) return false;
  codelists.value = seedDesignData(loadedCodelists.data, loadedCodelists.revision);
  return true;
}
async function loadUnits(projectId = props.projectId, isCurrent = null) {
  const loadedUnits = await api.cachedGetWithMetadata(`/api/projects/${projectId}/units`);
  if (projectId !== props.projectId || (isCurrent && !isCurrent())) return false;
  units.value = seedDesignData(loadedUnits.data, loadedUnits.revision);
  return true;
}

const LEGACY_FORCE_LANDSCAPE_KEY = 'crf_forceLandscape';
const LEGACY_FORCE_LANDSCAPE_MIGRATED_KEY = 'crf_forceLandscape_migrated_v1';

async function migrateLegacyForceLandscape(projectId) {
  if (typeof window === 'undefined' || !window.localStorage) return;
  const storage = window.localStorage;
  if (storage.getItem(LEGACY_FORCE_LANDSCAPE_MIGRATED_KEY) === 'true') {
    storage.removeItem(LEGACY_FORCE_LANDSCAPE_KEY);
    return;
  }
  if (storage.getItem(LEGACY_FORCE_LANDSCAPE_KEY) !== 'true') return;
  if (!projectId) return;
  let allOk = true;
  try {
    const loaded = await api.cachedGetWithMetadata(`/api/projects/${projectId}/forms`);
    let revision = loaded.revision;
    const targets = (loaded.data || []).filter((f) => (f.paper_orientation || 'auto') === 'auto');
    for (const f of targets) {
      try {
        const updated = await api.putWithMetadata(
          `/api/forms/${f.id}`,
          { paper_orientation: 'landscape' },
          { revision },
        );
        revision = updated.revision;
      } catch (err) {
        allOk = false;
        break;
      }
    }
    api.invalidateCache(`/api/projects/${projectId}/forms`);
  } catch (err) {
    allOk = false;
  }
  if (allOk) {
    storage.setItem(LEGACY_FORCE_LANDSCAPE_MIGRATED_KEY, 'true');
    storage.removeItem(LEGACY_FORCE_LANDSCAPE_KEY);
  }
}

function sortFormFieldsByOrder(fields) {
  return [...fields].sort((a, b) => {
    const orderA = a?.order_index ?? Number.MAX_SAFE_INTEGER;
    const orderB = b?.order_index ?? Number.MAX_SAFE_INTEGER;
    if (orderA !== orderB) return orderA - orderB;
    return (a?.id ?? 0) - (b?.id ?? 0);
  });
}

// ── 单横向表格编辑守卫（R2/R6）────────────────────────────────────────────
// 计数复用共享分组语义；仅对被操作字段做终态归一折算（标签/日志行/log 行标记为 0，
// 与后端 normalize_field_instance_inline_mark 一致），其余字段按现值 truthy 计数。

// 单字段操作（开关 / 快编 / 属性保存 / 草稿）：把 id 对应字段替换为 buildNextField(f) 后布局是否合规
function getInlineLayoutPreview(fields) {
  const preview = designerPreviewFields.value.find((field) => field.id === selectedFieldId.value && field.id !== DRAFT_FIELD_ID);
  if (!preview) return fields;
  return fields.map((field) => field.id === preview.id
    ? { ...field, inline_mark: preview.inline_mark, field_definition: preview.field_definition }
    : field);
}

function inlineLayoutAllowsField(targetId, buildNextField) {
  const ordered = sortFormFieldsByOrder(formFields.value);
  const allows = (fields) => isInlineTableCountAllowed(
    countInlineTableBlocks(fields),
    countInlineTableBlocks(fields.map((field) => {
      if (field.id !== targetId) return field;
      const next = buildNextField(field);
      return { ...next, inline_mark: canToggleInline(next) && next.inline_mark ? 1 : 0 };
    })),
  );
  // 同时保护已提交布局和当前可见布局，避免别的字段操作跨过尚未保存的类型分隔行。
  return allows(ordered) && allows(getInlineLayoutPreview(ordered));
}

function inlineLayoutAllowsEditorState(targetId, state) {
  return inlineLayoutAllowsField(targetId, (field) => ({
    ...field,
    inline_mark: state.inline_mark,
    field_definition: { ...field.field_definition, field_type: state.field_type },
  }));
}

// 整表操作（拖拽 / 键盘排序）：比较操作前后的实际顺序布局
function inlineLayoutAllowsFields(beforeFields, afterFields) {
  const allows = (before, after) => isInlineTableCountAllowed(
    countInlineTableBlocks(before), countInlineTableBlocks(after),
  );
  return allows(beforeFields, afterFields)
    && allows(getInlineLayoutPreview(beforeFields), getInlineLayoutPreview(afterFields));
}

// 返回 boolean：本次加载是否成功落地（被会话守卫吞掉时返回 false，调用方可决定是否原位保留草稿行）
async function loadFormFields(formId = selectedForm.value?.id ?? null) {
  const sessionId = ++formFieldsLoadSession;
  if (!formId) {
    formFields.value = [];
    selectedIds.value = [];
    return false;
  }
  const projectId = props.projectId;
  let snapshot;
  try {
    snapshot = await readProjectDesign(projectId, {
      formId,
      auxiliary: designerAuxiliaryLoaded.value,
      isCurrent: () =>
        sessionId === formFieldsLoadSession && selectedForm.value?.id === formId && props.projectId === projectId,
    });
  } catch (error) {
    if (error?.code === 'CONTEXT_CHANGED') return false;
    throw error;
  }
  if (sessionId !== formFieldsLoadSession || selectedForm.value?.id !== formId) return false;
  fieldsDesignSnapshot = cloneDesignState(snapshot);
  designSession.acceptLoaded(snapshot);
  if (snapshot.revision === committedHistoryRevision) historyDesignBaseline = cloneDesignState(snapshot);
  formFields.value = sortFormFieldsByOrder(snapshot.data.fields);
  if (snapshot.data.definitions) {
    fieldDefs.value = snapshot.data.definitions;
    codelists.value = seedDesignData(snapshot.data.codelists, snapshot.revision);
    units.value = seedDesignData(snapshot.data.units, snapshot.revision);
  }
  const savedForm = snapshot.data.forms.find((form) => form.id === formId);
  if (savedForm && selectedForm.value) Object.assign(selectedForm.value, savedForm);
  return true;
}
watch(
  () => selectedForm.value?.id ?? null,
  () => {
    // 撤销栈按表单维度，切换表单即清空，避免跨表单回放到错误目标。
    designerHistory.clear();
  },
);
watch(selectedForm, (form) => {
  void loadFormFields(form?.id ?? null).catch((error) => {
    if (!isDesignCancellation(error)) ElMessage.error(`设计加载失败：${error.message}`);
  });
});

// 刷新信号只更新已接受的展示数据，不升级打开的表单/字段/草稿基线。
watch(refreshKey, () => {
  void loadForms().catch((error) => {
    if (!isDesignCancellation(error)) ElMessage.error(`表单列表刷新失败：${error.message}`);
  });
  // 辅助数据与实例一起读取同一版本；未保存编辑时不把独立新读混进编辑器。
  if (
    selectedForm.value &&
    !hasDraft.value &&
    !isFieldPropDirty.value &&
    !savingDraft.value &&
    !designerHistory.busy.value &&
    !isReordering.value
  ) {
    void loadFormFields().catch((error) => {
      if (!isDesignCancellation(error)) ElMessage.error(`设计刷新失败：${error.message}`);
    });
  }
});
watch(viewMode, (nextMode) => {
  const normalizedMode = resolveInitialViewMode(editMode.value, nextMode);
  if (normalizedMode !== nextMode) {
    viewMode.value = normalizedMode;
    return;
  }
  writeStoredViewMode(normalizedMode);
});
watch(editMode, (enabled) => {
  const normalizedMode = resolveInitialViewMode(enabled, viewMode.value);
  if (normalizedMode !== viewMode.value) {
    viewMode.value = normalizedMode;
    return;
  }
  writeStoredViewMode(normalizedMode);
});

// 表单CRUD
async function addForm() {
  if (!isValidOptionalOid(newFormCode.value)) return ElMessage.warning(OID_ERROR);
  const newFormLengthError = editedOidLengthError({
    dbType: projectDbType.value,
    kind: 'form',
    candidate: newFormCode.value,
    baseline: newFormBaselineCode.value,
  });
  if (newFormLengthError) return ElMessage.warning(newFormLengthError);
  try {
    const created = await protectedApi.post(
      `/api/projects/${props.projectId}/forms`,
      {
      name: newFormName.value,
      code: newFormCode.value,
      domain: newFormDomain.value.trim() ? newFormDomain.value : null,
      },
      { baseline: newFormDesignBaseline },
    );
    showAddForm.value = false;
    newFormName.value = '';
    newFormCode.value = '';
    newFormDomain.value = '';
    await loadForms();
    invalidateFormSelectionSession();
    selectedForm.value = forms.value.find((f) => f.id === created.id) || created;
  } catch (e) {
    if (!isDesignCancellation(e)) ElMessage.error(e.message);
  }
}

async function delForm(f) {
  try {
    const refs = await api.get(`/api/forms/${f.id}/references`);
    if (refs.length) {
      const msg = truncRefs(
        refs.map((r) => r.visit_name),
        5,
        '\n',
      );
      return await showReferenceBlockedAlert(ElMessageBox, `该表单被以下访视引用，需先从相关访视中移除该表单：\n${msg}`);
    }
    await ElMessageBox.confirm(`删除表单 "${f.name}"？`, '确认', { type: 'warning' });
    await protectedApi.del(`/api/forms/${f.id}`);
    if (selectedForm.value?.id === f.id) {
      invalidateFormSelectionSession();
      selectedForm.value = null;
      formFields.value = [];
    }
    reloadForms();
  } catch (e) {
    if (!isDesignCancellation(e)) ElMessage.error(e.message);
  }
}

const selForms = ref([]);
async function batchDelForms() {
  try {
    const ids = selForms.value.map((f) => f.id);
    const items = [...selForms.value];
    const refsMap = await api.post(`/api/projects/${props.projectId}/forms/batch-references`, { ids });
    const toDelete = await confirmReferenceAwareBatchDelete(ElMessageBox, {
      items,
      refsMap,
      noun: '表单',
      nameOf: (f) => f.name,
      describeRefs: (refs) => truncRefs(refs.map((r) => r.visit_name), 3, '、'),
    });
    if (!toDelete.length) return;
    const deleteIds = toDelete.map((x) => x.id);
    const { deleted } = await protectedApi.post(`/api/projects/${props.projectId}/forms/batch-delete`, {
      ids: deleteIds,
    });
    selForms.value = [];
    if (deleteIds.includes(selectedForm.value?.id)) {
      invalidateFormSelectionSession();
      selectedForm.value = null;
      formFields.value = [];
    }
    reloadForms();
    if (toDelete.length < items.length) {
      ElMessage.success(buildPartialDeleteMessage('表单', deleted, items.length - toDelete.length));
    }
  } catch (e) {
    if (!isDesignCancellation(e)) ElMessage.error(e.message);
  }
}

async function copyForm(f) {
  // F1-R3：两层生命周期。项目列表结果只随「项目票据/项目id/鉴权/组件」失效（同项目内普通切换
  // 表单不再吞掉已提交副本的列表可见性与反馈）；选择绑定的候选采纳仍绑定原表单/选择会话。
  const projectId = props.projectId;
  const projectTicket = designerProjectTicket;
  const formId = selectedForm.value?.id ?? null;
  const selectionSession = formSelectionSession;
  const sourceRevision = formsDesignSnapshot.value?.revision;
  const authGeneration = getApiSessionGeneration();
  const projectCurrent = () =>
    !designerDisposed &&
    props.projectId === projectId &&
    designerProjectTicket === projectTicket &&
    getApiSessionGeneration() === authGeneration;
  const selectionCurrent = () =>
    projectCurrent() &&
    (selectedForm.value?.id ?? null) === (formId ?? null) &&
    formSelectionSession === selectionSession;
  try {
    // F1 过渡写入：整表复制响应携带服务器证明的前后标签；证明成立才推进本页快照。
    const result = await api.postWithTransitionMetadata(`/api/forms/${f.id}/copy`, {}, { revision: sourceRevision });
    // 已提交复制必失效原项目列表缓存——与当前项目/选择上下文无关。
    api.invalidateCache(`/api/projects/${projectId}/forms`);
    if (!projectCurrent()) return;
    const transition = { projectId, beforeRevision: result.beforeRevision, revision: result.revision };
    // 选择绑定采纳：项目会话在前检查，并把项目谓词传入采纳；原表单/选择会话仍绑定本次采纳。
    let adopted = null;
    if (selectionCurrent()) {
      adopted = await adoptOwnTransition(transition, { formId, selectionSession, isCurrent: projectCurrent });
    }
    if (!projectCurrent()) return;
    // 采纳 await 之后重查选择：选择已切换则不复用旧选择的完整候选，改走 forms-only 回退。
    if (adopted && !selectionCurrent()) adopted = null;
    // 回退读取发起前（采纳结果落定之后）固定快照身份/最近本页已接受写入标签/accepted 凭据；
    // 只有该读取期间的新变化能超越它——不与 POST 发起时比较，也不因选择切换本身而拒绝。
    const formsAtFallbackStart = formsDesignSnapshot.value;
    const ownAcceptedAtFallbackStart = latestOwnAcceptedRevision;
    const acceptedReceiptAtFallbackStart = designSession.accepted();
    let snapshot = adopted;
    if (!snapshot) {
      try {
        snapshot = await readProjectDesign(projectId, { cached: false, isCurrent: projectCurrent });
      } catch (error) {
        if (projectCurrent() && !isDesignCancellation(error)) {
          ElMessage.warning('表单已复制，但列表刷新失败，请刷新后核对，勿重复提交');
        }
        return;
      }
    }
    if (!projectCurrent()) return;
    // 回退读取在途被本页更新超越：保留新状态不安装；反馈按「实际当前成对列表」是否已含副本
    // id 如实二选一，绝不重发 POST，也绝不因读取期间的选择切换本身而拒绝。
    const superseded =
      formsDesignSnapshot.value !== formsAtFallbackStart ||
      latestOwnAcceptedRevision !== ownAcceptedAtFallbackStart ||
      designSession.accepted() !== acceptedReceiptAtFallbackStart;
    if (!superseded) {
      // 成对安装：列表与标签一起落地；只保留当前选中对象，不刷新字段/草稿或升级旧历史。
      forms.value = snapshot.data.forms;
      formsDesignSnapshot.value = cloneDesignState(snapshot);
      designSession.acceptLoaded(snapshot);
      syncSelectionAfterFormsRefresh();
    }
    // 成功反馈以「实际当前成对列表」是否含副本 id 为准；成功响应未携带副本 id 时（旧服务器/
    // 模拟边界）无法核验，保持既有反馈语义：仅未超越路径报成功，超越路径保守报告未显示。
    // 通用「已提交但响应体不可读」处理是既有独立 backlog，此处不扩化。
    const copyId = result.data?.id;
    const copyVisible = copyId == null ? !superseded : forms.value.some((item) => item.id === copyId);
    if (copyVisible) {
      ElMessage.success('复制成功');
    } else {
      ElMessage.warning('表单已复制，但当前列表尚未显示新表单，请刷新后核对，勿重复提交');
    }
  } catch (e) {
    ElMessage.error(e.message);
  }
}

function openEditForm(f) {
  editFormName.value = f.name;
  editFormCode.value = f.code || '';
  editFormDomain.value = f.domain ?? '';
  editFormPaperOrientation.value = f.paper_orientation || 'auto';
  // 行对象会被 reload 替换，打开时冻结原 OID 快照，不信任可变的 targetForm 引用
  editFormBaselineCode.value = f.code || '';
  editFormTarget.value = f;
  editFormDesignBaseline = cloneDesignState(formsDesignSnapshot.value);
  showEditForm.value = true;
}

function syncFormPropEditor(form = selectedForm.value) {
  const state = buildFormPropState(form);
  Object.assign(editFormProp, state);
  formPropBaseline.value = form ? { ...state } : null;
  const source = fieldsDesignSnapshot?.data.forms?.find((item) => item.id === form?.id);
  formPropDesignBaseline = cloneDesignState(source ? fieldsDesignSnapshot : formsDesignSnapshot.value);
}

const isFormPropDirty = computed(() => {
  if (!formPropBaseline.value) return false;
  return !sameFormPropState(formPropBaseline.value, {
    name: editFormProp.name,
    code: editFormProp.code,
    domain: editFormProp.domain,
    paper_orientation: editFormProp.paper_orientation,
  });
});

/**
 * Shared form-property PUT path for the edit dialog and the designer side pane.
 * Returns true on success, false on validation/cancel/error.
 */
async function persistFormProps({ name, code, domain, paper_orientation, targetForm, baselineCode, designBaseline }) {
  if (!targetForm?.id) return false;
  if (!String(name ?? '').trim()) {
    ElMessage.warning('表单名称不能为空');
    return false;
  }
  if (!isValidOptionalOid(code)) {
    ElMessage.warning(OID_ERROR);
    return false;
  }
  const codeLengthError = editedOidLengthError({
    dbType: projectDbType.value,
    kind: 'form',
    candidate: code,
    baseline: baselineCode,
  });
  if (codeLengthError) {
    ElMessage.warning(codeLengthError);
    return false;
  }
  const projectId = props.projectId;
  const selectionSession = formSelectionSession;
  const savedBase = designBaseline?.data?.forms?.find((form) => form.id === targetForm.id) || targetForm;
  try {
    const refs = await api.get(`/api/forms/${targetForm.id}/references`);
    if (refs.length) {
      const msg = truncRefs(
        refs.map((r) => r.visit_name),
        5,
        '、',
      );
      await ElMessageBox.confirm(`修改将影响以下访视：\n${msg}\n确认修改？`, '影响提醒', { type: 'warning' });
    }
    if (
      paper_orientation === 'portrait' &&
      targetForm?.id === selectedForm.value?.id &&
      needsLandscape.value
    ) {
      await ElMessageBox.confirm('当前内容较宽，纵向显示可能出现换行或截断，仍要保存？', '纸张方向提醒', {
        type: 'warning',
      });
    }
    if (projectId !== props.projectId || selectionSession !== formSelectionSession) return false;
    const updatedForm = await protectedApi.put(
      `/api/forms/${targetForm.id}`,
      {
      name,
      code,
      paper_orientation,
      // 未改动的历史域不回写；仅用户清空/改为空白时转 null，非空文本原样保存。
        ...(domain === (savedBase.domain ?? '') ? {} : { domain: domain.trim() ? domain : null }),
      },
      { baseline: designBaseline },
    );
    mergeFormIntoState(updatedForm);
    try {
      await reloadForms();
    } catch {
      ElMessage.warning('表单已保存，但列表刷新失败，请刷新后核对，勿重复提交');
    }
    if (selectedForm.value?.id === targetForm.id) {
      syncFormPropEditor(selectedForm.value);
    }
    return true;
  } catch (e) {
    if (!isDesignCancellation(e)) ElMessage.error(e?.message || String(e));
    return false;
  }
}

async function updateForm() {
  const ok = await persistFormProps({
    name: editFormName.value,
    code: editFormCode.value,
    domain: editFormDomain.value,
    paper_orientation: editFormPaperOrientation.value,
    targetForm: editFormTarget.value,
    baselineCode: editFormBaselineCode.value,
    designBaseline: editFormDesignBaseline,
  });
  if (ok) showEditForm.value = false;
}

async function saveFormProp() {
  if (designerHistory.busy.value || isReordering.value || savingDraft.value || isSavingFormProp.value) return false;
  if (!selectedForm.value) return false;
  isSavingFormProp.value = true;
  try {
    return await persistFormProps({
      name: editFormProp.name,
      code: editFormProp.code,
      domain: editFormProp.domain,
      paper_orientation: editFormProp.paper_orientation,
      targetForm: selectedForm.value,
      baselineCode: formPropBaseline.value?.code ?? '',
      designBaseline: formPropDesignBaseline,
    });
  } finally {
    isSavingFormProp.value = false;
  }
}

function cancelFormProp() {
  syncFormPropEditor(selectedForm.value);
}

async function resolveFormPropLeave({ actionText = '关闭' } = {}) {
  if (!isFormPropDirty.value) return true;
  try {
    await ElMessageBox.confirm(`表单属性修改尚未保存，保存或取消后将继续${actionText}。`, '表单属性未保存', {
      confirmButtonText: '保存',
      cancelButtonText: '取消',
      distinguishCancelAndClose: true,
      type: 'warning',
    });
    return await saveFormProp();
  } catch (e) {
    if (e === 'cancel') {
      cancelFormProp();
      return true;
    }
    return false;
  }
}

async function onSwitchFormFromDropdown(formId) {
  // el-select 在部分场景会把 option value 以 string 抛出；forms.id 为 number，严格 === 会匹配失败导致静默不切换
  const targetId =
    formId == null || formId === ''
      ? null
      : typeof formId === 'number'
        ? formId
        : Number(formId);
  if (targetId == null || Number.isNaN(targetId)) {
    formsTableRef.value?.setCurrentRow(selectedForm.value);
    return;
  }
  if ((selectedForm.value?.id ?? null) === targetId) return;
  const next = forms.value.find((f) => f.id === targetId || String(f.id) === String(formId)) || null;
  if (!next) {
    ElMessage.warning('未找到目标表单');
    formsTableRef.value?.setCurrentRow(selectedForm.value);
    return;
  }
  const previousId = selectedForm.value?.id ?? null;
  await selectForm(next);
  // 仅在切换成功后同步左表高亮；失败路径由 selectForm 内部恢复
  if ((selectedForm.value?.id ?? null) === next.id && next.id !== previousId) {
    const row =
      filteredForms.value.find((f) => f.id === next.id) ||
      forms.value.find((f) => f.id === next.id) ||
      selectedForm.value;
    formsTableRef.value?.setCurrentRow(row);
  }
}

// 点击设计器空白处回到表单属性：字段列表容器（onCanvasBlankClick）与
// designer-shell / 弹窗标题栏（onDesignerBlankClick）共用同一守卫链。
async function returnToFormProperties() {
  if (!selectedFieldId.value) return;
  if (designerHistory.busy.value || isReordering.value || savingDraft.value || isSavingFieldProp.value) return;
  const historyContext = captureDesignerHistoryContext();
  if (!historyContext) return;
  const canLeaveFieldProp = await resolveFieldPropLeave({ actionText: '回到表单属性' });
  if (!isCurrentDesignerHistoryContext(historyContext)) return;
  if (!canLeaveFieldProp) return;
  if (hasDraft.value) {
    const proceed = await confirmDiscardDraft();
    if (!isCurrentDesignerHistoryContext(historyContext)) return;
    if (!proceed) return;
  }
  resetFieldPropAutoSaveState();
  syncFormPropEditor(selectedForm.value);
}

async function onCanvasBlankClick(event) {
  if (event?.target?.closest?.('.ff-item')) return;
  await returnToFormProperties();
}

// 除两张卡片、各类控件、字段条目与分隔条以外，设计器主体/标题栏空白都回到表单属性。
// .fd-canvas-list 由 onCanvasBlankClick 处理，排除以免事件冒泡导致双弹保存确认。
const DESIGNER_BLANK_EXCLUDE_SELECTOR = [
  '.designer-preview-pane',
  '.designer-editor-card',
  'button',
  'input',
  'textarea',
  '.el-select',
  '.el-input',
  '.el-input-number',
  '.el-radio',
  '.el-checkbox',
  '.el-switch',
  '.ff-item',
  '.pane-v-resizer',
  '.pane-h-resizer',
  '.fd-canvas-list',
].join(',');

async function onDesignerBlankClick(event) {
  if (event?.target?.closest?.(DESIGNER_BLANK_EXCLUDE_SELECTOR)) return;
  await returnToFormProperties();
}

// 表单字段操作
async function confirmFormChange() {
  if (!selectedForm.value) return;
  const refs = await api.get(`/api/forms/${selectedForm.value.id}/references`);
  if (refs.length) {
    const msg = truncRefs(
      refs.map((r) => r.visit_name),
      5,
      '、',
    );
    await ElMessageBox.confirm(`当前表单被以下访视引用，修改将影响这些访视：\n${msg}\n确认继续？`, '影响提醒', {
      type: 'warning',
    });
  }
}

// ── 撤销 / 恢复回放辅助 ────────────────────────────────────────────────────
// 由删除前的字段实例构造可直接 POST 重建的 payload（含 order_index 与全部属性）。
function buildFormFieldCreatePayload(ff) {
  return {
    field_definition_id: ff.field_definition_id ?? null,
    is_log_row: ff.is_log_row ?? 0,
    order_index: ff.order_index ?? null,
    required: ff.required ?? 0,
    label_override: ff.label_override ?? null,
    help_text: ff.help_text ?? null,
    default_value: ff.default_value ?? null,
    inline_mark: ff.inline_mark ?? 0,
    bg_color: ff.bg_color ?? null,
    text_color: ff.text_color ?? null,
    label_bold: ff.label_bold ?? 1,
    label_font_size: ff.label_font_size ?? null,
  };
}

function buildCopyDraft(ff, definitions, formId) {
  const sourceOrderIndex = Number.isInteger(Number(ff.order_index)) ? Number(ff.order_index) : 0;
  const sourceDefinition = ff.field_definition || {};
  const variableName = buildCopyVariableName(
    definitions.map((definition) => definition?.variable_name),
    sourceDefinition.variable_name,
  );
  return {
    ...buildFormFieldCreatePayload(ff),
    id: DRAFT_FIELD_ID,
    __draft: true,
    __draftOrigin: 'copy',
    __draftOrderIndex: sourceOrderIndex + 1,
    // 创建态标签 OID 种子快照（等价 withLabelOidSeed；本函数会被测试按固定参数抽取求值，
    // 不得引入新的模块级标识符，故内联构造）
    __labelOidSeed: {
      variable_name: variableName,
      field_type: sourceDefinition.field_type ?? null,
    },
    form_id: formId,
    field_definition_id: null,
    is_log_row: 0,
    order_index: sourceOrderIndex + 0.5,
    field_definition: {
      ...sourceDefinition,
      id: DRAFT_FIELD_ID,
      variable_name: variableName,
    },
  };
}

function buildReplaySnapshot(ff) {
  return {
    formFieldPayload: buildFormFieldCreatePayload(ff),
    fieldDefinitionPayload: isLabelFieldDefinition(ff?.field_definition)
      ? buildFieldDefinitionCreatePayload(ff.field_definition)
      : null,
  };
}

// R9：单条 / 批量删除撤销共用一个原子恢复请求（restore-batch）。
// 任何条目失败或终态违反单横向表格规则时后端零写入，前端据此保证不产生部分恢复。
async function restoreFieldsFromSnapshots(formId, snapshots) {
  return protectedApi.post(`/api/forms/${formId}/fields/restore-batch`, {
    items: snapshots.map((snapshot) => ({
      form_field: snapshot.formFieldPayload,
      field_definition: isValidRequiredOid(snapshot.fieldDefinitionPayload?.variable_name)
        ? snapshot.fieldDefinitionPayload
        : null,
    })),
  });
}

// 单条删除撤销：走批量恢复端点的 1 条请求（含标签定义缺失兜底），返回新建实例。
async function recreateFieldFromSnapshot(formId, snapshot) {
  const restored = await restoreFieldsFromSnapshots(formId, [snapshot]);
  return restored[0];
}

// 抓取属性编辑前/后的字段定义 + 实例状态，用于属性编辑的正/逆回放。
function snapshotFieldPropState(ff) {
  if (!ff) return null;
  const fd = ff.field_definition || {};
  // fd 键集由 DEFINITION_PAYLOAD_KEYS 派生（含结构键）：新增定义键自动进入
  // 历史快照，回放共享更新时不会再被默认值静默重置
  return {
    required: ff.required ?? 0,
    label_override: ff.label_override ?? null,
    help_text: ff.help_text ?? null,
    default_value: ff.default_value || null,
    inline_mark: ff.inline_mark ?? 0,
    bg_color: ff.bg_color ?? null,
    text_color: ff.text_color ?? null,
    label_bold: ff.label_bold ?? 1,
    label_font_size: ff.label_font_size ?? null,
    fd: Object.fromEntries(DEFINITION_PAYLOAD_KEYS.map((key) => [key, fd[key] ?? null])),
  };
}

function sameFieldPropState(a, b) {
  return JSON.stringify(a) === JSON.stringify(b);
}

// 重新加载列表与预览，并在被影响字段仍选中时同步属性编辑器。
async function reloadAfterReplay(formId, { defs = false, focusFieldId = null } = {}) {
  if (formId) api.invalidateCache(`/api/forms/${formId}/fields`);
  try {
    if (defs) {
      api.invalidateCache(`/api/projects/${props.projectId}/field-definitions`);
      await loadFieldDefs();
    }
    await loadFormFields(formId);
    if (focusFieldId && selectedFieldId.value === focusFieldId) {
      const fresh = formFields.value.find((f) => f.id === focusFieldId);
      if (fresh) selectField(fresh);
    }
    return true;
  } catch (error) {
    // 所有调用者均已收到成功的写响应。GET 失败不是写失败，不能保留历史栈让同一命令重放。
    ElMessage.warning('操作已提交，但列表刷新失败；历史已推进，请刷新后核对，勿重复提交');
    return false;
  }
}

// 原子回放：一次 binding-profile 请求完成定义/绑定/实例/清理，undo / redo 共用。
// 写入成功后的重载只负责视图收敛；GET 失败不把已提交的撤销重新留在原栈。
async function replayBindingProfile(historyContext, ffId, command, { focusFieldId = ffId } = {}) {
  const result = await protectedApi.put(`/api/form-fields/${ffId}/binding-profile`, command);
  await reloadAfterReplay(historyContext?.formId, { defs: true, focusFieldId });
  return result;
}

// 记录一次排序命令（拖拽与键盘排序共用）。
function recordReorderHistory(historyContext, previousOrder, nextOrder) {
  const formId = historyContext?.formId;
  recordDesignerHistory(historyContext, {
    label: '排序',
    ids: { previousOrder, nextOrder },
    undo: async (ids) => {
      await protectedApi.post(`/api/forms/${formId}/fields/reorder`, { ordered_ids: ids.previousOrder });
      await reloadAfterReplay(formId);
    },
    redo: async (ids) => {
      await protectedApi.post(`/api/forms/${formId}/fields/reorder`, { ordered_ids: ids.nextOrder });
      await reloadAfterReplay(formId);
    },
  });
}

// 统一执行撤销 / 恢复：失败时提示并保持栈状态，不静默吞错。
async function runHistory(direction) {
  if (
    designerHistory.busy.value ||
    isReordering.value ||
    savingDraft.value ||
    isSavingFieldProp.value
  ) return;
  const historyContext = captureDesignerHistoryContext();
  if (hasDraft.value) {
    const proceed = await confirmDiscardDraft();
    if (historyContext && !isCurrentDesignerHistoryContext(historyContext)) return;
    if (!proceed) return;
  }
  try {
    await (direction === 'undo' ? designerHistory.undo() : designerHistory.redo());
  } catch (e) {
    if (isDesignCancellation(e)) return;
    ElMessage.error(`${direction === 'undo' ? '撤回' : '恢复'}失败：${e?.message || '后端回放出错'}`);
    if (e?.code === 'HISTORY_CONTEXT_CHANGED' || e?.code === 'TARGET_CHANGED' || e?.code === 'STALE_STATE') return;
    if (e?.message !== INLINE_TABLE_LIMIT_MESSAGE && selectedForm.value)
      void loadFormFields().catch((error) => ElMessage.error(error.message));
  }
}
function captureDesignerReloadInput() {
  return JSON.stringify({
    form: editFormProp,
    field: editProp,
    fieldId: selectedFieldId.value,
    generation: designerEditGeneration,
    draft: hasDraft.value,
    bgInput: customBgColorInput.value,
    textInput: customTextColorInput.value,
  });
}

async function reloadDesignerContext() {
  if (designerHistory.busy.value || isReordering.value || savingDraft.value || isSavingFieldProp.value) return;
  const context = captureDesignerHistoryContext();
  const projectId = props.projectId;
  try {
    const canLeave = await resolveDesignerLeave({ actionText: '重新载入设计' });
    if (!canLeave || !isCurrentDesignerHistoryContext(context)) return;
    // LOW-2：放弃旧编辑已清除基线时，先于确认出口恢复已显示字段/基线，
    // 使取消重载后编辑器仍可用（新输入可变脏保存）；取消路径零读取零写入。
    if (selectedFieldId.value && selectedFieldId.value !== DRAFT_FIELD_ID && !fieldPropBaseline.value) {
      const selected = getSelectedFormField();
      if (selected) selectField(selected);
    }
    await ElMessageBox.confirm(
      '重新读取最新设计；成功后清空本表单旧撤销/重做记录。未保存输入须先通过保存/取消确认处理。继续？',
      '重新载入设计',
      {
        confirmButtonText: '重新载入',
        cancelButtonText: '保留当前内容',
        type: 'warning',
      },
    );
    const inputAtReadStart = captureDesignerReloadInput();
    // R4：读取发起时固定两侧投影对象身份、最近本页已接受写入标签与 accepted 凭据身份、鉴权会话。
    // GET 在途期间本页写入/刷新照常进行；落地前同步重查（乐观排序/新状态一律不被旧候选回退）。
    const fieldsAtReadStart = fieldsDesignSnapshot;
    const formsAtReadStart = formsDesignSnapshot.value;
    const ownAcceptedAtReadStart = latestOwnAcceptedRevision;
    const acceptedReceiptAtReadStart = designSession.accepted();
    const authGenerationAtStart = getApiSessionGeneration();
    const snapshot = await readProjectDesign(projectId, {
      formId: context.formId,
      auxiliary: true,
      cached: false,
      isCurrent: () => isCurrentDesignerHistoryContext(context) && props.projectId === projectId,
    });
    // LOW-1：上下文丢失=取消（静默）必须先于原始输入比较——否则读取中鉴权代变化/卸载且
    // 编辑内容已变时，会在已离开的会话里发出「编辑内容已变化」警示。
    if (
      designerDisposed ||
      !isCurrentDesignerHistoryContext(context) ||
      props.projectId !== projectId ||
      getApiSessionGeneration() !== authGenerationAtStart
    ) {
      return;
    }
    if (captureDesignerReloadInput() !== inputAtReadStart) {
      ElMessage.warning('重新载入未应用：读取期间编辑内容已变化，当前输入和撤销记录已保留');
      return;
    }
    // R4：读取期间本页有新提交、或落地瞬间仍有进行中的本页操作
    // （历史回放/排序/草稿保存/字段保存/成员变更）=如实拒绝安装，保留新显示、成对快照与既有撤销。
    // in-flight 写入不能指望稍后的409补救（它可能按旧标签接受）；以下检查与安装之间不得插入 await。
    if (
      fieldsDesignSnapshot !== fieldsAtReadStart ||
      formsDesignSnapshot.value !== formsAtReadStart ||
      latestOwnAcceptedRevision !== ownAcceptedAtReadStart ||
      designSession.accepted() !== acceptedReceiptAtReadStart ||
      designerHistory.busy.value ||
      isReordering.value ||
      savingDraft.value ||
      isSavingFieldProp.value ||
      isFieldMembershipBusy()
    ) {
      ElMessage.warning('重新载入未应用：读取期间本页有新操作或仍在进行的操作，当前显示和撤销记录已保留');
      return;
    }
    const form = snapshot.data.forms.find((item) => item.id === context.formId);
    if (!form) throw new Error('原表单已不存在，请重新选择表单；当前内容未清空');
    fieldsDesignSnapshot = cloneDesignState(snapshot);
    forms.value = snapshot.data.forms;
    formsDesignSnapshot.value = cloneDesignState(snapshot);
    designSession.acceptLoaded(snapshot);
    formFields.value = sortFormFieldsByOrder(snapshot.data.fields);
    fieldDefs.value = snapshot.data.definitions;
    codelists.value = seedDesignData(snapshot.data.codelists, snapshot.revision);
    units.value = seedDesignData(snapshot.data.units, snapshot.revision);
    syncSelectionAfterFormsRefresh();
    resetFieldPropAutoSaveState();
    syncFormPropEditor(selectedForm.value);
    designerHistory.clear();
    committedHistoryRevision = snapshot.revision;
    historyDesignBaseline = cloneDesignState(snapshot);
  } catch (error) {
    if (!isDesignCancellation(error)) ElMessage.error(`重新载入失败：${error.message}`);
  }
}
function handleUndo() {
  if (designerHistory.canUndo.value) void runHistory('undo');
}
function handleRedo() {
  if (designerHistory.canRedo.value) void runHistory('redo');
}

async function copyFormField(ff) {
  if (isDraftField(ff)) return;
  if (designerHistory.busy.value || isReordering.value || isSavingFieldProp.value || savingDraft.value) return;
  if (copyingFieldIds.value.has(ff.id)) return;
  const historyContext = captureDesignerHistoryContext();
  if (!historyContext) return;

  // 不可执行的复制先拒绝，避免先提示保存/丢弃而损失原有草稿或脏输入。
  const sourceBeforePrompts = formFields.value.find((field) => field.id === ff.id) || ff;
  if (!(sourceBeforePrompts.is_log_row && sourceBeforePrompts.field_definition_id == null)) {
    const copied = buildCopyDraft(sourceBeforePrompts, fieldDefs.value, historyContext.formId);
    const draft = { ...copied, inline_mark: canToggleInline(copied) && copied.inline_mark ? 1 : 0 };
    const persistedFields = formFields.value.filter((field) => !isDraftField(field));
    if (!inlineLayoutAllowsFields(persistedFields, [...persistedFields, draft])) {
      ElMessage.error(INLINE_TABLE_LIMIT_MESSAGE);
      return;
    }
  }
  copyingFieldIds.value = new Set([...copyingFieldIds.value, ff.id]);
  try {
    const canLeaveFieldProp = await resolveFieldPropLeave({ actionText: '复制字段' });
    if (!canLeaveFieldProp) return;
    // 从表单属性视图进入复制结果选中时，先处理未保存的表单属性（镜像 onSelectFieldClick）
    if (!selectedFieldId.value) {
      const canLeaveFormProp = await resolveFormPropLeave({ actionText: '复制字段' });
      if (!canLeaveFormProp) return;
    }
    if (hasDraft.value) {
      const proceed = await confirmDiscardDraft();
      if (!isCurrentDesignerHistoryContext(historyContext)) return;
      if (!proceed) return;
    }
    if (isReordering.value || !isCurrentDesignerHistoryContext(historyContext)) return;
    const formId = historyContext.formId;
    const currentField = formFields.value.find((field) => field.id === ff.id) || ff;
    const isLogRow = Boolean(currentField.is_log_row) && currentField.field_definition_id == null;

    if (!isLogRow) {
      const copied = buildCopyDraft(currentField, fieldDefs.value, formId);
      const draft = { ...copied, inline_mark: canToggleInline(copied) && copied.inline_mark ? 1 : 0 };
      const nextFields = [...formFields.value, draft];
      if (!inlineLayoutAllowsFields(formFields.value, nextFields)) {
        ElMessage.error(INLINE_TABLE_LIMIT_MESSAGE);
        return;
      }
      formFields.value = nextFields;
      selectField(draft);
      return;
    }

    const baseInstancePayload = {
      ...buildFormFieldCreatePayload(currentField),
      order_index: (currentField.order_index ?? 0) + 1,
    };
    let createdFormField;
    beginFieldMembershipMutation();
    try {
      createdFormField = await protectedApi.post(
        `/api/forms/${formId}/fields`,
        {
        ...baseInstancePayload,
        field_definition_id: null,
        },
        { historyContext },
      );

      api.invalidateCache(`/api/forms/${formId}/fields`);
      if (!isCurrentDesignerHistoryContext(historyContext)) return;
      if (isReordering.value) return;

      await reloadAfterReplay(formId, { defs: false });
      if (!isCurrentDesignerHistoryContext(historyContext)) return;
      if (isReordering.value) return;
      const created = formFields.value.find((field) => field.id === createdFormField.id);
      if (created) selectField(created);

      recordDesignerHistory(historyContext, {
        label: '复制字段',
        ids: { ffId: createdFormField.id, fdId: null },
        undo: async (ids) => {
          await protectedApi.del(`/api/form-fields/${ids.ffId}`);
          await reloadAfterReplay(formId, { defs: false });
        },
        redo: async (ids, { remapId }) => {
          const recreated = await protectedApi.post(`/api/forms/${formId}/fields`, {
            ...baseInstancePayload,
            field_definition_id: null,
          });
          remapId(ids.ffId, recreated.id);
          await reloadAfterReplay(formId, { defs: false });
        },
      });
    } finally {
      endFieldMembershipMutation();
    }
  } catch (error) {
    if (!isDesignCancellation(error)) ElMessage.error(error.message);
  } finally {
    const next = new Set(copyingFieldIds.value);
    next.delete(ff.id);
    copyingFieldIds.value = next;
  }
}

async function removeField(ff) {
  if (isSavingFieldProp.value || savingDraft.value) return;
  if (isDraftField(ff)) {
    try {
      await confirmDelete(ElMessageBox.confirm, { targetText: `草稿字段 "${getFormFieldDisplayLabel(ff)}"` });
      removeDraftFromState();
    } catch (e) {
      if (!isDesignCancellation(e)) ElMessage.error(e.message);
    }
    return;
  }
  if (designerHistory.busy.value && !isDraftField(ff)) return;
  if (isReordering.value) return;
  if (deletingFieldIds.value.has(ff.id)) return;
  const historyContext = captureDesignerHistoryContext();
  if (!historyContext) return;
  const formId = historyContext.formId;
  let snapshot = buildReplaySnapshot(ff);
  const shouldReloadDefs = Boolean(snapshot.fieldDefinitionPayload);
  const shouldResetSelectedField = selectedFieldId.value === ff.id;
  try {
    await confirmFormChange();
    if (!isCurrentDesignerHistoryContext(historyContext)) return;
    if (isReordering.value) return;
    deletingFieldIds.value = new Set([...deletingFieldIds.value, ff.id]);
    beginFieldMembershipMutation();
    try {
      await protectedApi.del(`/api/form-fields/${ff.id}`, {
        historyContext,
        onAccepted: ({ before }) => {
          const actual = before.fields?.find((field) => field.id === ff.id);
          if (actual) snapshot = buildReplaySnapshot(actual);
        },
      });
      api.invalidateCache(`/api/forms/${formId}/fields`);
      if (!isCurrentDesignerHistoryContext(historyContext)) return;
      if (isReordering.value) return;
      formFields.value = formFields.value.filter((f) => f.id !== ff.id);
      if (shouldResetSelectedField) resetFieldPropAutoSaveState();
      await reloadAfterReplay(formId, { defs: shouldReloadDefs });
      recordDesignerHistory(historyContext, {
        label: '删除字段',
        ids: { ffId: ff.id },
        undo: async (ids, { remapId }) => {
          const recreated = await recreateFieldFromSnapshot(formId, snapshot);
          remapId(ids.ffId, recreated.id);
          await reloadAfterReplay(formId, { defs: shouldReloadDefs });
        },
        redo: async (ids) => {
          await protectedApi.del(`/api/form-fields/${ids.ffId}`);
          await reloadAfterReplay(formId, { defs: shouldReloadDefs });
        },
      });
    } finally {
      endFieldMembershipMutation();
    }
  } catch (e) {
    if (!isDesignCancellation(e)) ElMessage.error(e.message);
  } finally {
    const next = new Set(deletingFieldIds.value);
    next.delete(ff.id);
    deletingFieldIds.value = next;
  }
}

async function batchDelete() {
  if (isSavingFieldProp.value || savingDraft.value || designerHistory.busy.value || isReordering.value) return;
  if (!selectedIds.value.length) return;
  const historyContext = captureDesignerHistoryContext();
  if (!historyContext) return;
  const formId = historyContext.formId;
  const ids = [...selectedIds.value];
  const shouldResetSelectedField = selectedFieldId.value != null && ids.includes(selectedFieldId.value);
  let snapshots = formFields.value
    .filter((f) => ids.includes(f.id))
    .map((f) => ({ ffId: f.id, snapshot: buildReplaySnapshot(f) }));
  const shouldReloadDefs = snapshots.some((item) => Boolean(item.snapshot.fieldDefinitionPayload));
  try {
    await confirmFormChange();
    if (!isCurrentDesignerHistoryContext(historyContext)) return;
    if (isReordering.value) return;
    beginFieldMembershipMutation();
    try {
      await protectedApi.post(
        `/api/forms/${formId}/fields/batch-delete`,
        { ids },
        {
          historyContext,
          onAccepted: ({ before }) => {
            snapshots = (before.fields || [])
              .filter((field) => ids.includes(field.id))
              .map((field) => ({ ffId: field.id, snapshot: buildReplaySnapshot(field) }));
          },
        },
      );
      api.invalidateCache(`/api/forms/${formId}/fields`);
      if (!isCurrentDesignerHistoryContext(historyContext)) return;
      if (isReordering.value) return;
      selectedIds.value = [];
      if (shouldResetSelectedField) resetFieldPropAutoSaveState();
      await reloadAfterReplay(formId, { defs: shouldReloadDefs });
      recordDesignerHistory(historyContext, {
        label: '批量删除',
        ids: { ffIds: ids },
        undo: async (entryIds, { remapId }) => {
          // 原子批量恢复：一次请求按快照顺序重建全部实例/标签定义；失败时零写入，
          // 不改写快照 id、不 remap，栈保持可重试。
          const restored = await restoreFieldsFromSnapshots(formId, snapshots.map(({ snapshot }) => snapshot));
          // SQLite 可能复用旧 rowid：先停泊到临时标识，再统一换成新 ID，避免置换链互相覆盖。
          const parkedIds = snapshots.map((_, i) => `__restore_${formId}_${i}__`);
          snapshots.forEach((snapshot, i) => remapId(snapshot.ffId, parkedIds[i]));
          restored.forEach((recreated, i) => {
            remapId(parkedIds[i], recreated.id);
            snapshots[i].ffId = recreated.id;
          });
          await reloadAfterReplay(formId, { defs: shouldReloadDefs });
        },
        redo: async (entryIds) => {
          await protectedApi.post(`/api/forms/${formId}/fields/batch-delete`, { ids: entryIds.ffIds });
          await reloadAfterReplay(formId, { defs: shouldReloadDefs });
        },
      });
    } finally {
      endFieldMembershipMutation();
    }
  } catch (e) {
    if (!isDesignCancellation(e)) ElMessage.error(e.message);
  }
}

// 拖拽排序
function onDragStart(ff, e) {
  if (designerHistory.busy.value || isReordering.value || isFieldMembershipBusy() || isSavingFieldProp.value || savingDraft.value) {
    e?.preventDefault();
    return;
  }
  if (e?.dataTransfer) e.dataTransfer.effectAllowed = 'move';
  dragSrcId.value = ff.id;
}
function onDragOver(e, idx) {
  e.preventDefault();
  if (e.dataTransfer) e.dataTransfer.dropEffect = 'move';
  dragOverIdx.value = idx;
}
function onDragLeave() {
  dragOverIdx.value = null;
}
function normalizeFormFieldOrder(fields) {
  return fields.map((field, index) => ({ ...field, order_index: index + 1 }));
}

async function persistFieldReorder(historyContext, previousFields, normalized) {
  if (isReordering.value || isFieldMembershipBusy()) return false;
  const formId = historyContext.formId;
  let previousOrder = previousFields.map((f) => f.id);
  const nextOrder = normalized.map((f) => f.id);
  // 单横向表格守卫：会拆出/新增横向块的移动在乐观替换与请求前就地拒绝
  if (!inlineLayoutAllowsFields(previousFields, normalized)) {
    ElMessage.error(INLINE_TABLE_LIMIT_MESSAGE);
    return false;
  }
  isReordering.value = true;
  formFields.value = normalized;
  let reviewedReorder = false;
  try {
    // 直接接受时 protectedWrite 已按精确重排推进本页快照；审阅后接受只取实际提交前顺序作撤销依据，随后重读最新设计。
    await protectedApi.post(
      `/api/forms/${formId}/fields/reorder`,
      { ordered_ids: nextOrder },
      {
        historyContext,
        cancelText: '放弃本次排序',
        onAccepted: ({ before, reviewed }) => {
          previousOrder = sortFormFieldsByOrder(before.fields || []).map((field) => field.id);
          reviewedReorder = reviewed;
        },
      },
    );
    api.invalidateCache(`/api/forms/${formId}/fields`);
    if (!isCurrentDesignerHistoryContext(historyContext)) return false;
    recordReorderHistory(historyContext, previousOrder, nextOrder);
    if (reviewedReorder) reloadAfterReviewedWrite(formId);
    return true;
  } catch (e) {
    if (isCurrentDesignerHistoryContext(historyContext)) {
      if (e?.message === INLINE_TABLE_LIMIT_MESSAGE) {
        // 业务拒绝（并发竞态）：精确还原旧顺序与选中上下文，不做整表重载
        formFields.value = previousFields;
        ElMessage.error(e.message);
        return false;
      }
      formFields.value = previousFields;
      ElMessage.warning('排序保存失败，已恢复');
      loadFormFields(formId);
    }
    return false;
  } finally {
    isReordering.value = false;
  }
}

// 拖拽提示线是目标行的上边框，即“插入到该行之前”的边界；N 行共有 N+1 个边界。
// 在统一可见逻辑顺序中定位源与边界，删除源字段后仅当源位于边界前方时边界前移一位。
async function commitFieldDropAtBoundary(previousFields, boundaryIndex) {
  if (designerHistory.busy.value || isReordering.value || isFieldMembershipBusy() || isSavingFieldProp.value || savingDraft.value) return;
  const srcIdx = previousFields.findIndex((f) => f.id === dragSrcId.value);
  if (srcIdx === -1) return;
  if (hasDraft.value) return ElMessage.warning('请先保存或丢弃新增字段草稿');
  const insertIndex = boundaryIndex - (srcIdx < boundaryIndex ? 1 : 0);
  if (insertIndex === srcIdx) return;
  const historyContext = captureDesignerHistoryContext();
  if (!historyContext) return;
  const arr = [...previousFields];
  const [item] = arr.splice(srcIdx, 1);
  arr.splice(insertIndex, 0, item);
  await persistFieldReorder(historyContext, previousFields, normalizeFormFieldOrder(arr));
}

async function onDrop(e, targetId) {
  e.preventDefault();
  if (e.dataTransfer) e.dataTransfer.dropEffect = 'move';
  dragOverIdx.value = null;
  const previousFields = sortFormFieldsByOrder(formFields.value);
  const boundaryIdx = previousFields.findIndex((f) => f.id === targetId);
  if (boundaryIdx === -1) return;
  await commitFieldDropAtBoundary(previousFields, boundaryIdx);
}

// 列表末尾落点：拖入末尾区域即移动到绝对末尾（第 N+1 个边界）
async function onDropAtListEnd(e) {
  e.preventDefault();
  if (e.dataTransfer) e.dataTransfer.dropEffect = 'move';
  dragOverIdx.value = null;
  await commitFieldDropAtBoundary(sortFormFieldsByOrder(formFields.value), formFields.value.length);
}

// 键盘排序与焦点
const fieldItemRefs = ref({});
onBeforeUpdate(() => {
  fieldItemRefs.value = {};
});

// 批量选择框（行内点击与空格键共用）：selectedIds 为字段 id 数组，按成员切换
function toggleFieldSelection(ff) {
  const id = ff.id,
    idx = selectedIds.value.indexOf(id);
  if (idx > -1) selectedIds.value.splice(idx, 1);
  else selectedIds.value.push(id);
}

async function handleFieldKeydown(event, field, index) {
  const { key, ctrlKey } = event;
  if (!['ArrowUp', 'ArrowDown', 'Enter', ' '].includes(key)) return;
  event.preventDefault();
  if (key === 'Enter') {
    await onSelectFieldClick(field);
    return;
  }
  if (key === ' ') {
    if (isDraftField(field)) return;
    toggleFieldSelection(field);
    return;
  }
  if (ctrlKey && (designerHistory.busy.value || isReordering.value || isFieldMembershipBusy())) return;
  const move = async (from, to) => {
    if (designerHistory.busy.value || isReordering.value || isFieldMembershipBusy() || isSavingFieldProp.value || savingDraft.value) return;
    if (to < 0 || to >= formFields.value.length) return;
    if (hasDraft.value) return ElMessage.warning('请先保存或丢弃新增字段草稿');
    const historyContext = captureDesignerHistoryContext();
    if (!historyContext) return;
    const previousFields = formFields.value;
    const arr = [...previousFields];
    const [item] = arr.splice(from, 1);
    arr.splice(to, 0, item);
    const saved = await persistFieldReorder(historyContext, previousFields, normalizeFormFieldOrder(arr));
    if (saved) {
      nextTick(() => {
        if (!isCurrentDesignerHistoryContext(historyContext)) return;
        fieldItemRefs.value[formFields.value[to].id]?.focus();
      });
    }
  };
  if (ctrlKey) {
    if (key === 'ArrowUp') await move(index, index - 1);
    else if (key === 'ArrowDown') await move(index, index + 1);
  } else {
    let nextIdx = key === 'ArrowUp' ? index - 1 : index + 1;
    if (nextIdx >= 0 && nextIdx < formFields.value.length) fieldItemRefs.value[formFields.value[nextIdx].id]?.focus();
  }
}

// 字段库自动完成：OID / 字段标签两个输入框共用同一套候选（模糊搜索 + 当前/已添加状态）。
const formFieldDefinitionIds = computed(() =>
  formFields.value.map((f) => f.field_definition_id).filter((id) => id != null),
);
// 点击候选后才设置；手输同名 OID 不自动换绑。
const selectedDefinitionId = ref(null);
const candidateOid = ref(null);
// 点击候选时的候选定义快照（撤销候选换绑时需要恢复其共享内容）。
let candidateBeforeDefinition = null;
let inlineLayoutRollback = null;

function rememberInlineLayoutChange(nextType) {
  const field = getSelectedFormField();
  if (!editProp.inline_mark || canToggleInline({ ...field, field_definition: { field_type: nextType } })) return;
  // 仅保存这次类型/候选切换的依赖值；名称、颜色、字体仍由当前编辑器持有。
  const keys = [...DEFINITION_PAYLOAD_KEYS.filter((key) => key !== 'label' && key in editProp), 'default_value', 'inline_mark'];
  inlineLayoutRollback = {
    editor: Object.fromEntries(keys.map((key) => [key, editProp[key]])),
    labelOidSession,
    definitionId: selectedDefinitionId.value,
    oid: candidateOid.value,
    definition: candidateBeforeDefinition,
  };
}

function restoreInlineLayoutChange() {
  if (!inlineLayoutRollback) return;
  Object.assign(editProp, inlineLayoutRollback.editor);
  labelOidSession = inlineLayoutRollback.labelOidSession;
  selectedDefinitionId.value = inlineLayoutRollback.definitionId;
  candidateOid.value = inlineLayoutRollback.oid;
  candidateBeforeDefinition = inlineLayoutRollback.definition;
  inlineLayoutRollback = null;
}

// DEC2：定义级比较与写入共用同一套类型归一基线（日期默认格式、类型无关键清理）。
function comparableDefinitionPayload(definition) {
  return normalizeDefinitionPayload(definition, DATE_FORMAT_OPTIONS, DEFAULT_DATE_FORMATS);
}

// DEC3 单一决策源：影响确认（saveSelectedFieldProp）与保存命令（saveFieldProp）
// 用同一组参数构造，保证「是否弹窗」与「是否写共享定义」永远一致。
function buildSelectedFieldCommandArgs(ff, editorState) {
  return {
    currentDefinitionId: ff.field_definition_id,
    currentDefinitionOid: ff.field_definition?.variable_name ?? null,
    currentDefinitionPayload: comparableDefinitionPayload(ff.field_definition),
    editorState,
    selectedDefinitionId: selectedDefinitionId.value,
    candidateOid: candidateOid.value,
    candidateDefinitionPayload: comparableDefinitionPayload(candidateBeforeDefinition),
  };
}

function buildOidCandidates(keyword) {
  const ff = getSelectedFormField();
  return buildAutocompleteCandidates({
    definitions: fieldDefs.value.filter(isVisibleInFieldLibrary),
    keyword,
    currentDefinitionId: ff?.field_definition_id ?? null,
    formFieldDefinitionIds: formFieldDefinitionIds.value,
    excludeOwnFormFieldId: ff?.field_definition_id ?? null,
  });
}

// el-autocomplete 的 fetch-suggestions 接口（两个输入框共用同一套字段库候选）。
function fetchFieldDefSuggestions(queryString, callback) {
  callback(buildOidCandidates(queryString));
}

// 明确点击候选（DEC1）：只替换候选定义级内容；编辑器中未保存的展示属性
//（颜色/加粗/字号，含 'default' 哨兵）原样保留，default_value / inline_mark
// 按候选类型以编辑器当前值归一。基线不回写：「取消」仍可完整恢复原绑定与属性。
function selectAutocompleteCandidate(item) {
  if (isSavingFieldProp.value || savingDraft.value || !item || item.state === CANDIDATE_STATE_ADDED) return;
  const ff = getSelectedFormField();
  const definition = item.definition;
  if (!inlineLayoutAllowsEditorState(ff.id, { ...editProp, field_type: definition.field_type })) {
    ElMessage.error(INLINE_TABLE_LIMIT_MESSAGE);
    return;
  }
  rememberInlineLayoutChange(definition.field_type);
  selectedDefinitionId.value = definition.id;
  candidateOid.value = definition.variable_name;
  candidateBeforeDefinition = buildDefinitionPayload(definition);
  const currentInlineMark = editProp.inline_mark ? 1 : 0;
  const inlineAllowed = canToggleInline({ ...ff, field_definition: definition });
  const normalizedInlineMark = inlineAllowed ? currentInlineMark : 0;
  const supportsDefaultValue = isDefaultValueSupported(definition.field_type, Boolean(normalizedInlineMark));
  const normalizedDefaultValue = supportsDefaultValue
    ? normalizeDefaultValue(editProp.default_value || '', !normalizedInlineMark)
    : null;
  Object.assign(
    editProp,
    hydrateEditorFromCandidate({
      editor: editProp,
      definition,
      instance: ff || {},
      normalizedDefaultValue,
      normalizedInlineMark,
    }),
  );
  // 与 selectField 一致：水合后立即按候选类型归一，类型 watcher 变成幂等空操作
  Object.assign(editProp, syncFieldTypeSpecificProps(editProp, editProp.field_type, DATE_FORMAT_OPTIONS, DEFAULT_DATE_FORMATS));
  if (isDraftField(ff)) applyEditorToDraft();
}

// 渲染逻辑
function getPreviewField(ff) {
  if (!ff?.field_definition) return null;
  return {
    field_type: ff.field_definition.field_type,
    label: ff.field_definition.label,
    checkbox_label: ff.field_definition.checkbox_label,
    options: ff.field_definition.codelist?.options || [],
    unit_symbol: ff.field_definition.unit?.symbol,
    integer_digits: ff.field_definition.integer_digits,
    decimal_digits: ff.field_definition.decimal_digits,
    date_format: ff.field_definition.date_format,
  };
}

function canToggleInline(ff) {
  const type = ff?.field_definition?.field_type || '';
  return !ff?.is_log_row && type !== '标签' && type !== '日志行';
}

// normal 表 control 列宽（cm）：按整张表单的 render groups + 纸张方向解析（显式
// landscape 或 mixed_landscape → 23.36），镜像后端 _build_form_table 的宽度选择。
function normalColumnCm(groupIndex, group, scope) {
  const resizer = getResizer('normal', 2, groupIndex, group, scope);
  const controlFrac = resizer?.colRatios?.[1];
  if (controlFrac == null) return null;
  const formGroups = scope === 'designer' ? designerRenderGroups.value : renderGroups.value;
  const availableCm = resolveNormalTableAvailableCm(formGroups, selectedFormPaperOrientation.value);
  return controlFrac * availableCm;
}

function normalFillChars(groupIndex, group, scope) {
  const columnCm = normalColumnCm(groupIndex, group, scope);
  return columnCm == null ? null : computeFillLineCharCount(columnCm);
}

function resolveInlineHostGroups(fields) {
  if (renderGroups.value.some((group) => group.type === 'inline' && group.fields === fields)) return renderGroups.value;
  if (designerRenderGroups.value.some((group) => group.type === 'inline' && group.fields === fields)) {
    return designerRenderGroups.value;
  }
  return renderGroups.value;
}

// 共享预览渲染函数（previewCellRender.js）：cell / inline 默认值策略经适配器注入，
// 渲染分组来源复用本组件的 resolveInlineHostGroups。与原本地实现等价，
// 由 tests/previewCellRender.test.js 的黄金参考矩阵锁定。
const { renderCellHtml, getInlineRows, getInlineColumnCms, getInlineFillChars } = createPreviewCellRenderers({
  toRendererField: getPreviewField,
  getCellValue: (ff) => getScopedDefaultValue(ff, false),
  getInlineValue: (ff) => getScopedDefaultValue(ff),
  renderFallback: renderCtrlTextHtml,
  resolveHostGroups: resolveInlineHostGroups,
  getPaperOrientation: () => selectedFormPaperOrientation.value,
});

// 主预览与全屏预览一致按 order_index/id 排序后分组：草稿行（数组尾部追加、
// order_index 携带小数插入位）不得在预览里因数组原序伪造出第二个横向块。
const renderGroups = computed(() => buildFormDesignerRenderGroups(sortFormFieldsByOrder(formFields.value)));

// 预览视图模型：把模板内按单元格反复调用的纯函数提前算好（segments / inlineRows /
// mergeSpans / labelValueSpans），模板只读属性，消除 inline 表 colspan 的 O(M²) 重建。
// 复用本组件内同名纯函数，保证渲染输出与原模板逐元素相等。
const previewModelHelpers = {
  buildSegments: buildFormDesignerUnifiedSegments,
  getInlineRows,
  getInlineFillChars,
  getInlineColumnCms,
  computeMergeSpans,
  computeLabelValueSpans,
};
const renderGroupsView = computed(() => buildPreviewGroupViewModels(renderGroups.value, previewModelHelpers));

const designerVisibleFields = computed(() => {
  return sortFormFieldsByOrder(formFields.value).map((field, index) => ({
    ...field,
    _displayOrder: index + 1,
  }));
});

function resolveCodelist(codelistId) {
  return codelists.value.find((item) => item.id === codelistId) || null;
}

function resolveUnit(unitId) {
  return units.value.find((item) => item.id === unitId) || null;
}

function normalizePreviewDefaultValue(fieldType, inlineMark, defaultValue) {
  if (!isDefaultValueSupported(fieldType, Boolean(inlineMark))) return '';
  return normalizeDefaultValue(defaultValue ?? '', !inlineMark);
}

function applyPreviewSnapshot(baseField, snapshot) {
  if (!snapshot) return baseField;
  if (baseField.is_log_row) {
    return {
      ...baseField,
      label_override: snapshot.label ?? baseField.label_override,
      bg_color: Object.prototype.hasOwnProperty.call(snapshot, 'bg_color')
        ? snapshot.bg_color
        : (baseField.bg_color ?? null),
      text_color: Object.prototype.hasOwnProperty.call(snapshot, 'text_color')
        ? snapshot.text_color
        : (baseField.text_color ?? null),
      label_bold: Object.prototype.hasOwnProperty.call(snapshot, 'label_bold')
        ? snapshot.label_bold
        : (baseField.label_bold ?? 1),
      label_font_size: Object.prototype.hasOwnProperty.call(snapshot, 'label_font_size')
        ? snapshot.label_font_size
        : (baseField.label_font_size ?? null),
    };
  }

  const fieldDefinition = baseField.field_definition || {};
  const fieldType = snapshot.field_type ?? fieldDefinition.field_type ?? '文本';
  const inlineMark = snapshot.inline_mark ?? baseField.inline_mark ?? 0;
  const supportsUnit = fieldType === '文本' || fieldType === '数值';
  const supportsDateFormat = ['日期', '日期时间', '时间'].includes(fieldType);
  const codelistId = isChoiceField(fieldType) ? (snapshot.codelist_id ?? fieldDefinition.codelist_id ?? null) : null;
  const unitId = supportsUnit ? (snapshot.unit_id ?? fieldDefinition.unit_id ?? null) : null;

  return {
    ...baseField,
    default_value: normalizePreviewDefaultValue(
      fieldType,
      inlineMark,
      snapshot.default_value ?? baseField.default_value,
    ),
    inline_mark: inlineMark,
    bg_color: Object.prototype.hasOwnProperty.call(snapshot, 'bg_color')
      ? snapshot.bg_color
      : (baseField.bg_color ?? null),
    text_color: Object.prototype.hasOwnProperty.call(snapshot, 'text_color')
      ? snapshot.text_color
      : (baseField.text_color ?? null),
    label_bold: Object.prototype.hasOwnProperty.call(snapshot, 'label_bold')
      ? snapshot.label_bold
      : (baseField.label_bold ?? 1),
    label_font_size: Object.prototype.hasOwnProperty.call(snapshot, 'label_font_size')
      ? snapshot.label_font_size
      : (baseField.label_font_size ?? null),
    field_definition: {
      ...fieldDefinition,
      label: snapshot.label ?? fieldDefinition.label,
      variable_name: snapshot.variable_name ?? fieldDefinition.variable_name,
      field_type: fieldType,
      integer_digits: fieldType === '数值' ? (snapshot.integer_digits ?? fieldDefinition.integer_digits) : null,
      decimal_digits: fieldType === '数值' ? (snapshot.decimal_digits ?? fieldDefinition.decimal_digits) : null,
      date_format: supportsDateFormat ? (snapshot.date_format ?? fieldDefinition.date_format) : null,
      checkbox_label: fieldType === '复选'
        ? (snapshot.checkbox_label ?? fieldDefinition.checkbox_label ?? null)
        : null,
      codelist_id: codelistId,
      unit_id: unitId,
      codelist: codelistId ? resolveCodelist(codelistId) : null,
      unit: unitId ? resolveUnit(unitId) : null,
    },
  };
}

const liveEditSnapshot = computed(() => {
  if (!selectedFieldId.value) return null;
  return buildFieldPropSnapshot(selectedFieldId.value);
});
const designerPreviewFields = computed(() => {
  return designerVisibleFields.value.map((field) => {
    const liveSnapshot = liveEditSnapshot.value?.fieldId === field.id ? liveEditSnapshot.value : null;
    return applyPreviewSnapshot(field, liveSnapshot);
  });
});
const designerRenderGroups = computed(() => buildFormDesignerRenderGroups(designerPreviewFields.value));
const designerRenderGroupsView = computed(() =>
  buildPreviewGroupViewModels(designerRenderGroups.value, previewModelHelpers),
);
const showAcrfAnnotations = computed(() => editMode.value && viewMode.value === 'aCRF');

function currentAnnotationBaseline() {
  return fieldsDesignSnapshot || formsDesignSnapshot.value;
}
// 审阅确认后的覆盖不借审阅数据推进旧快照：重读一致设计，让画面与后续写入基线一起对齐到最新状态。
function reloadAfterReviewedWrite(formId) {
  api.invalidateCache(`/api/forms/${formId}/fields`);
  void Promise.all([reloadForms(), loadFormFields(formId)]).catch((error) => {
    if (!isDesignCancellation(error)) ElMessage.error(`刷新最新设计失败：${error.message}`);
  });
}
// 标注快照自带基线，离开表单/项目时也按原基线落地一次；仅仍停留在该表单才可审阅冲突。
// 排队快照的旧基线沿本页写入链换成最新精确快照，连续拖动不会与自己冲突；外部变化仍需审阅。
function persistAnnotationSnapshot(snapshot) {
  const url = `/api/forms/${snapshot.formId}`;
  const body = {
    annotation_positions: Object.keys(snapshot.annotation_positions || {}).length
      ? snapshot.annotation_positions
      : null,
  };
  return designSession.write('patch', url, body, {
    baseline: latestOwnBaseline(snapshot.designBaseline),
    detached: true,
    cancelText: '放弃本次拖动',
    reviewable: () => selectedForm.value?.id === snapshot.formId,
    invalidate: [`/api/forms/${snapshot.formId}/fields`, `/api/projects/${snapshot.projectId}/forms`],
    onAccepted: (accepted) => {
      acceptOwnDesignWrite(accepted, { method: 'patch', url, body });
      if (accepted.reviewed && selectedForm.value?.id === snapshot.formId) reloadAfterReviewedWrite(snapshot.formId);
    },
  });
}

const annotationDrag = useAcrfAnnotationDrag({
  apiClient: api,
  getDesignBaseline: () => cloneDesignState(currentAnnotationBaseline()),
  persistSnapshot: persistAnnotationSnapshot,
  getCurrentPositions: (formId) => getFormAnnotationPositions(formId),
  applyOptimisticPositions: (formId, annotationPositions) => applyFormAnnotationPositions(formId, annotationPositions),
  onPersisted: (updatedForm) => {
    mergeFormIntoState(updatedForm);
  },
  onError: (error, snapshot) => {
    // 会话/项目上下文失效：不提交也不提示；冲突审阅中明确放弃：不报错，直接重读真实位置。
    if (error?.code === 'CONTEXT_CHANGED') return;
    if (error !== 'cancel' && error !== 'close') ElMessage.error(`aCRF 标注位置保存失败：${error.message}`);
    if (snapshot?.projectId != null) {
      api.invalidateCache(`/api/projects/${snapshot.projectId}/forms`);
    }
    if (snapshot?.formId != null) {
      api.invalidateCache(`/api/forms/${snapshot.formId}/fields`);
    }
    void reloadForms();
  },
});

function getFieldAnnotationTarget(formField) {
  const key = getFieldOidAnnotationText(formField);
  if (!key || selectedForm.value?.id == null) return null;
  return {
    formId: selectedForm.value.id,
    projectId: props.projectId,
    key,
  };
}

function getFormAnnotationTarget(form) {
  const text = getFormDomainAnnotationText(form);
  if (!text || form?.id == null) return null;
  return {
    formId: form.id,
    projectId: props.projectId,
    key: ANNOTATION_FORM_KEY,
  };
}

function isAnnotationDraggable(target) {
  return Boolean(showAcrfAnnotations.value && target?.formId != null && target?.key);
}

function hasAnnotationOverrideForTarget(target) {
  return Boolean(target?.key && hasAnnotationOverride(getFormAnnotationPositions(target.formId), target.key));
}

function getAnnotationStyle(text, kind, target) {
  return buildAnnotationStyle({
    text,
    kind,
    deltaY01cm: readAnnotationDelta01Cm(getFormAnnotationPositions(target?.formId), target?.key),
  });
}

function onAnnotationPointerDown(target, event) {
  if (!isAnnotationDraggable(target)) return;
  annotationDrag.onAnnotationPointerDown(target, event);
}

function resetAnnotationPosition(target) {
  if (!target) return;
  annotationDrag.resetAnnotationPosition(target);
}

async function flushAnnotationPositionSave(options = {}) {
  return annotationDrag.flushPending(options);
}

const needsLandscape = computed(() =>
  renderGroups.value.some((g) => g.type === 'unified' || (g.type === 'inline' && g.fields.length > 4)),
);
const designerNeedsLandscape = computed(() =>
  designerRenderGroups.value.some((g) => g.type === 'unified' || (g.type === 'inline' && g.fields.length > 4)),
);
const selectedFormPaperOrientation = computed(() => selectedForm.value?.paper_orientation || 'auto');
function resolveLandscape(orientation, autoFlag) {
  if (orientation === 'landscape') return true;
  if (orientation === 'portrait') return false;
  return autoFlag;
}
const landscapeMode = computed(() => resolveLandscape(selectedFormPaperOrientation.value, needsLandscape.value));
const designerLandscapeMode = computed(() =>
  resolveLandscape(selectedFormPaperOrientation.value, designerNeedsLandscape.value),
);

// 预览表格列宽拖拽（R5）：per-group 隔离（同一表单内多张表可独立调整）
// formIdRef / tableKindRef 以 computed 形式传入 useColumnResize，切表单时自动 rehydrate；
// defaultsSource 使用工厂闭包，基于内容驱动的 planner 计算默认比例（与 width_planning.py 对齐）。
const formIdRef = computed(() => selectedForm.value?.id);
const resizerCache = new Map();
const rowResizerCache = new Map();
watch(
  () => selectedForm.value?.id,
  () => {
    resizerCache.clear();
    rowResizerCache.clear();
  },
);

/**
 * 旧键格式正则：匹配 <groupIndex>-<kind>-<colCount> 格式
 * 用于迁移到新格式。
 */

// 旧格式键检测与迁移已集中到 useColumnResize.js（R4）：此处仅接线调用。

function buildResizerDefaultsFactory(kind, colCount, group) {
  if (kind === 'normal') {
    return () => {
      const fractions = planNormalColumnFractions(group?.fields || []);
      return fractions.length === 2 ? fractions : [0.5, 0.5];
    };
  }
  if (kind === 'inline') {
    return () => {
      const fractions = planInlineColumnFractions(group?.fields || []);
      return fractions.length === colCount ? fractions : Array.from({ length: colCount }, () => 1 / colCount);
    };
  }
  if (kind === 'unified') {
    return () => {
      const unifiedColCount = group?.colCount || colCount;
      const segments = buildFormDesignerUnifiedSegments(group?.fields || []);
      const fractions = planUnifiedColumnFractions(segments, unifiedColCount);
      return fractions.length === unifiedColCount
        ? fractions
        : Array.from({ length: unifiedColCount }, () => 1 / unifiedColCount);
    };
  }
  return () => Array.from({ length: colCount }, () => 1 / colCount);
}
function getResizer(kind, colCount, groupIndex, group, scope = 'main') {
  if (selectedForm.value?.id == null || !group) return null;
  const tableInstanceId = buildTableInstanceId(kind, group.fields || []);
  const legacyMapKey = `${groupIndex}-${kind}-${colCount}`;
  const mapKey = `${scope}:${kind}:${colCount}:${tableInstanceId}`;

  if (!resizerCache.has(mapKey)) {
    migrateLegacyColumnWidthKey(selectedForm.value.id, tableInstanceId, legacyMapKey);

    const tableKindRef = computed(() => tableInstanceId);
    const defaultsFactory = buildResizerDefaultsFactory(kind, colCount, group);
    resizerCache.set(mapKey, useColumnResize(formIdRef, tableKindRef, defaultsFactory));
  }
  return resizerCache.get(mapKey);
}
function getRowResizer(kind, group) {
  if (selectedForm.value?.id == null || !group) return null;
  const tableInstanceId = buildTableInstanceId(kind, group.fields || []);
  if (!rowResizerCache.has(tableInstanceId)) {
    rowResizerCache.set(
      tableInstanceId,
      useRowResize(
        formIdRef,
        computed(() => tableInstanceId),
      ),
    );
  }
  return rowResizerCache.get(tableInstanceId);
}

function getPreviewGroupColumnCount(group) {
  if (!group) return 0;
  if (group.type === 'normal') return 2;
  if (group.type === 'inline') return group.fields.length;
  if (group.type === 'unified') return group.colCount || 0;
  return 0;
}

// 全屏设计器对话框关闭后内容仍保留挂载；重新打开时需要显式从 localStorage
// 回灌列宽/行高覆盖，避免主预览已调整而全屏预览仍停留在旧缓存对象上。
function refreshPreviewOverrideState(groups, scope = 'main') {
  groups.forEach((group, groupIndex) => {
    const colCount = getPreviewGroupColumnCount(group);
    if (colCount > 0) {
      const resizer = getResizer(group.type, colCount, groupIndex, group, scope);
      resizer?.rehydrate?.();
    }
    const rowResizer = getRowResizer(group.type, group);
    rowResizer?.rehydrate?.();
  });
}

function refreshDesignerPreviewOverrides() {
  refreshPreviewOverrideState(renderGroupsView.value, 'main');
  refreshPreviewOverrideState(designerRenderGroupsView.value, 'designer');
}

// 两栏布局：外层左右 38/62（横向拖拽），左栏字段列表/属性卡 50/50（纵向拖拽）。
// 比例注入 CSS 变量，窄屏（≤1100px）由媒体查询整体改为上下堆叠。
const { ratio: mainSplitRatio, startResize: startMainSplitResize } = usePaneSplit(
  'crf:designer:main-split',
  0.38,
  { axis: 'horizontal', min: 0.2, max: 0.8 },
);
const { ratio: leftSplitRatio, startResize: startLeftSplitResize } = usePaneSplit(
  'crf:designer:left-split',
  0.5,
);
const mainSplitStyle = computed(() => ({
  '--main-first': `${mainSplitRatio.value}fr`,
  '--main-second': `${1 - mainSplitRatio.value}fr`,
}));
const leftSplitStyle = computed(() => ({
  '--left-first': `${leftSplitRatio.value}fr`,
  '--left-second': `${1 - leftSplitRatio.value}fr`,
}));

// 设计备注弹窗：独立草稿，「确定」一次保存 /「取消」丢弃，无自动保存、无防抖。
const showNotesDialog = ref(false);
const previewDesignNotesText = computed(() => String(selectedForm.value?.design_notes ?? ''));
// 顶栏空间有限：摘要有换行时只显示第一行（有后续内容补省略号），完整原文交给悬浮提示按原样分行
const headerDesignNotesSummary = computed(() => summarizeDesignNotes(previewDesignNotesText.value));
const headerDesignNotesTooltip = computed(() => normalizeDesignNotesTooltip(previewDesignNotesText.value));

function openNotesDialog() {
  showNotesDialog.value = true;
}

// 备注弹窗自行提交；直接接受时其依据版本即本页快照版本，按精确效果推进本页快照并记入写入链。
// F2：审阅确认跨过外部变化时（依据标签既不是本页快照标签也不是提交后标签），旧画布/基线
// 不能被审阅数据祝福；只把无未保存输入的干净编辑器一致重读到最新状态，脏缓冲、草稿、
// 打开中的编辑值与旧撤销栈一律保留原基线（其后续写入各自审阅；显式「重新载入设计」仍是唯一清栈路径）。
function reviewedNotesCrossedExternalGap({ formId, revision, baselineRevision }) {
  if (!revision || !baselineRevision || formId !== (selectedForm.value?.id ?? null)) return false;
  const hostRevision = (fieldsDesignSnapshot || formsDesignSnapshot.value)?.revision ?? null;
  return Boolean(hostRevision) && hostRevision !== baselineRevision && hostRevision !== revision;
}
async function synchronizeCleanEditorsAfterReviewedNotes(formId) {
  if ((selectedForm.value?.id ?? null) !== formId) return;
  const clean = () =>
    !hasDraft.value &&
    !isFieldPropDirty.value &&
    !savingDraft.value &&
    !designerHistory.busy.value &&
    !isReordering.value;
  if (!clean()) return;
  const projectId = props.projectId;
  // R2：同步固定发起时的选择会话与鉴权会话。A→B→A 回到同一表单 id 也是新会话，迟到的
  // 一致重读不得安装；会话失效/项目切换/卸载一律静默放弃（脏基线保留，下一次写入照常审阅）。
  const selectionSession = formSelectionSession;
  const authGeneration = getApiSessionGeneration();
  // 任一较新的展示读取先落地后，旧备注候选都已失效；标签不透明，不能用修订号排序。
  const fieldsAtReadStart = fieldsDesignSnapshot;
  const formsAtReadStart = formsDesignSnapshot.value;
  const operationCurrent = () =>
    !designerDisposed &&
    (selectedForm.value?.id ?? null) === formId &&
    props.projectId === projectId &&
    formSelectionSession === selectionSession &&
    getApiSessionGeneration() === authGeneration &&
    fieldsDesignSnapshot === fieldsAtReadStart &&
    formsDesignSnapshot.value === formsAtReadStart &&
    clean();
  try {
    const snapshot = await readProjectDesign(projectId, {
      formId,
      auxiliary: designerAuxiliaryLoaded.value,
      isCurrent: operationCurrent,
    });
    if (!operationCurrent()) return;
    // R2 候选新鲜度：候选内容在发起时捕获，落地时若本页已有更快的写入沿链越过该候选标签
    // （如表单属性保存），安装会把已提交的新值整体回退成旧值——此时静默放弃（脏基线保留，
    // 下一次写入照常审阅）。外部变化不可达链尖端，仍交由下一次受保护写入审阅。
    if (
      latestOwnAcceptedRevision &&
      snapshot.revision !== latestOwnAcceptedRevision &&
      ownDesignChain.reaches(snapshot.revision, latestOwnAcceptedRevision)
    ) {
      return;
    }

    fieldsDesignSnapshot = cloneDesignState(snapshot);
    formsDesignSnapshot.value = cloneDesignState(snapshot);
    designSession.acceptLoaded(snapshot);
    forms.value = snapshot.data.forms;
    syncSelectionAfterFormsRefresh();
    formFields.value = sortFormFieldsByOrder(snapshot.data.fields);
    if (snapshot.data.definitions) {
      fieldDefs.value = snapshot.data.definitions;
      codelists.value = seedDesignData(snapshot.data.codelists, snapshot.revision);
      units.value = seedDesignData(snapshot.data.units, snapshot.revision);
    }
    // 只重置干净编辑器的显示与基线；脏缓冲/草稿/打开中的冻结弹窗一律不碰。
    if (!hasDraft.value && !isFieldPropDirty.value) {
      const selected = formFields.value.find((field) => field.id === selectedFieldId.value);
      if (selected) selectField(selected);
    }
    if (!isFormPropDirty.value) syncFormPropEditor(selectedForm.value);
  } catch (error) {
    if (!isDesignCancellation(error)) ElMessage.error(`刷新最新设计失败：${error.message}`);
  }
}
function onNotesDialogSaved({ formId, designNotes, form, revision, baselineRevision }) {
  const crossedExternalGap = reviewedNotesCrossedExternalGap({ formId, revision, baselineRevision });
  if (form?.id === formId && revision && baselineRevision) {
    acceptOwnDesignWrite({ data: form, revision, baselineRevision }, { method: 'put', url: `/api/forms/${formId}` });
  }
  mergeFormIntoState({ id: formId, design_notes: designNotes });
  if (crossedExternalGap) void synchronizeCleanEditorsAfterReviewedNotes(formId);
}

// el-table 的 @current-change 在 :data（filteredForms 每次返回新数组）重算或程序化
// setCurrentRow 之后，会以「当前已选中行」重新 emit 一次 current-change。若直接透传给
// selectForm，这类回显会命中 selectForm 的同 id 分支并 `formSelectionAttempt += 1`，
// 从而作废正在进行中的下拉切换（selectForm(目标) 在后续 await 处静默 return，永不 commit）。
// 用户点击其它行时 el-table 只会以「不同行」触发 current-change，故过滤 null 与同 id 回显是安全的。
function onFormsTableCurrentChange(row) {
  if (!row) return;
  if ((row.id ?? null) === (selectedForm.value?.id ?? null)) return;
  return selectForm(row);
}

async function selectForm(nextForm) {
  const currentForm = selectedForm.value;
  if ((currentForm?.id ?? null) === (nextForm?.id ?? null)) {
    formSelectionAttempt += 1;
    return;
  }
  if (designerHistory.busy.value || isReordering.value || savingDraft.value || isSavingFieldProp.value) {
    formSelectionAttempt += 1;
    formsTableRef.value?.setCurrentRow(currentForm);
    return;
  }
  const selectionSession = formSelectionSession;
  const projectId = props.projectId;
  const selectionAttempt = ++formSelectionAttempt;
  if (hasDraft.value) {
    const proceed = await confirmDiscardDraft();
    if (!isFormSelectionAttemptCurrent(selectionAttempt, selectionSession, projectId)) return;
    if (!proceed) {
      formsTableRef.value?.setCurrentRow(currentForm);
      return;
    }
  }
  const annotationFlushSucceeded = await flushAnnotationPositionSave({ cancelActiveDrag: true });
  if (!isFormSelectionAttemptCurrent(selectionAttempt, selectionSession, projectId)) return;
  if (!annotationFlushSucceeded && currentForm?.id) {
    formsTableRef.value?.setCurrentRow(currentForm);
    return;
  }
  const canLeaveFieldProp = await resolveFieldPropLeave({
    resetOptions: { preserveEditor: true },
    actionText: '切换表单',
  });
  if (!isFormSelectionAttemptCurrent(selectionAttempt, selectionSession, projectId)) return;
  if (!canLeaveFieldProp) {
    formsTableRef.value?.setCurrentRow(currentForm);
    return;
  }
  const canLeaveFormProp = await resolveFormPropLeave({ actionText: '切换表单' });
  if (!isFormSelectionAttemptCurrent(selectionAttempt, selectionSession, projectId)) return;
  if (!canLeaveFormProp) {
    formsTableRef.value?.setCurrentRow(currentForm);
    return;
  }
  resetFieldPropAutoSaveState();
  invalidateFormSelectionSession();
  formFields.value = [];
  selectedIds.value = [];
  selectedForm.value = nextForm || null;
  syncFormPropEditor(selectedForm.value);
}

// 快速编辑
const showQuickEdit = ref(false);
const quickEditField = ref(null);
const quickEditProp = reactive({
  label: '',
  field_type: '',
  bg_color: '',
  text_color: '',
  inline_mark: false,
  default_value: '',
  label_bold: 1,
  label_font_size: 'default',
});
function openQuickEdit(ff) {
  if (isSavingFieldProp.value || savingDraft.value) return;
  if (isDraftField(ff)) return; // 草稿无真实实例 id，禁止快编（saveQuickEdit 会 PUT /form-fields/__draft__）
  if (ff?.is_log_row || ff?.field_definition?.field_type === '日志行') return;
  quickEditField.value = ff;
  quickEditDesignBaseline = cloneDesignState(fieldsDesignSnapshot);
  Object.assign(quickEditProp, {
    label: getFormFieldDisplayLabel(ff) || '',
    field_type: ff.field_definition?.field_type || '',
    bg_color: ff.bg_color || '',
    text_color: ff.text_color || '',
    inline_mark: !!ff.inline_mark,
    default_value: ff.default_value || '',
    label_bold: ff.label_bold === 0 ? 0 : 1,
    label_font_size: ff.label_font_size || 'default',
  });
  showQuickEdit.value = true;
}

watch(
  () => quickEditProp.inline_mark,
  (nextInlineMark) => {
    // 打开弹窗时的水合不属于用户改动；只验证偏离当前实例的编辑值。
    if (!showQuickEdit.value || nextInlineMark === Boolean(quickEditField.value?.inline_mark)) return;
    void onQuickEditInlineChange(nextInlineMark);
  },
);

async function onQuickEditInlineChange(nextInlineMark) {
  const fieldId = quickEditField.value.id;
  if (inlineLayoutAllowsField(fieldId, (field) => ({ ...field, inline_mark: nextInlineMark ? 1 : 0 }))) return;
  // 先让受控复选框同步这次输入，再回退其值，原生 checked 状态才能同步恢复。
  await nextTick();
  quickEditProp.inline_mark = !nextInlineMark;
  ElMessage.error(INLINE_TABLE_LIMIT_MESSAGE);
}

// DesignerWordPreview 的函数 props：resizer 缓存、渲染适配器与注释拖拽接线都留在本组件，
// 按引用透传给两处预览实例（状态与缓存仍由父组件单点持有，见 state-management §4）。
const previewHandlers = {
  getResizer,
  getRowResizer,
  renderCellHtml,
  normalFillChars,
  openQuickEdit,
  getFormDomainAnnotationText,
  getFieldOidAnnotationText,
  getFormAnnotationTarget,
  getFieldAnnotationTarget,
  isAnnotationDraggable,
  hasAnnotationOverrideForTarget,
  getAnnotationStyle,
  onAnnotationPointerDown,
  resetAnnotationPosition,
};
async function saveQuickEdit() {
  if (isSavingFieldProp.value || !quickEditField.value) return;
  if (isReordering.value) return;
  const historyContext = captureDesignerHistoryContext();
  if (!historyContext) return;
  const formId = historyContext.formId;
  const fieldId = quickEditField.value.id;
  // 单横向表格守卫：快编改变横向标记前先按终态预检；拒绝时仅回滚布局位并保留弹窗
  if (!inlineLayoutAllowsField(fieldId, (field) => ({ ...field, inline_mark: quickEditProp.inline_mark ? 1 : 0 }))) {
    quickEditProp.inline_mark = Boolean(quickEditField.value.inline_mark);
    ElMessage.error(INLINE_TABLE_LIMIT_MESSAGE);
    return;
  }
  try {
    const supportsDefaultValue = isDefaultValueSupported(quickEditProp.field_type, Boolean(quickEditProp.inline_mark));
    const normalizedDefaultValue = supportsDefaultValue
      ? normalizeDefaultValue(quickEditProp.default_value, !quickEditProp.inline_mark)
      : '';
    const command = buildInstanceOnlyProfileCommand({
      instance: {
        label_override: quickEditProp.label,
        bg_color: quickEditProp.bg_color || null,
        text_color: quickEditProp.text_color || null,
        inline_mark: quickEditProp.inline_mark ? 1 : 0,
        default_value: normalizedDefaultValue || null,
        label_bold: quickEditProp.label_bold,
        label_font_size: quickEditProp.label_font_size === 'default' ? null : quickEditProp.label_font_size,
      },
    });
    const updated = await protectedApi.put(`/api/form-fields/${fieldId}/binding-profile`, command, {
      baseline: quickEditDesignBaseline,
    });
    const updatedField = updated.form_field ?? null;
    api.invalidateCache(`/api/forms/${formId}/fields`);
    // 写成功先失效缓存；仅当 formId+session 仍匹配当前设计器上下文时才改本地 UI。
    if (!isCurrentDesignerHistoryContext(historyContext)) return;
    const sourceField = formFields.value.find((field) => field.id === fieldId) || quickEditField.value;
    const currentField = updatedField
      ? { ...sourceField, ...updatedField }
      : {
          ...sourceField,
          label_override: quickEditProp.label,
          bg_color: quickEditProp.bg_color || null,
          text_color: quickEditProp.text_color || null,
          inline_mark: quickEditProp.inline_mark ? 1 : 0,
          default_value: normalizedDefaultValue || null,
          label_bold: quickEditProp.label_bold,
          label_font_size: quickEditProp.label_font_size === 'default' ? null : quickEditProp.label_font_size,
        };
    quickEditField.value = currentField;
    syncSelectedField(currentField, { syncEditor: false });
    if (!isReordering.value) {
      await loadFormFields(formId);
      if (!isCurrentDesignerHistoryContext(historyContext)) return;
      const refreshed = formFields.value.find((item) => item.id === fieldId);
      if (refreshed && selectedFieldId.value === refreshed.id && !isFieldPropDirty.value) selectField(refreshed);
    }
    ElMessage.success('已保存');
    showQuickEdit.value = false;
  } catch (e) {
    if (e?.message === INLINE_TABLE_LIMIT_MESSAGE) {
      quickEditProp.inline_mark = Boolean(quickEditField.value.inline_mark);
      ElMessage.error(INLINE_TABLE_LIMIT_MESSAGE);
      return;
    }
    ElMessage.error('保存失败: ' + e.message);
  }
}

async function toggleInline(ff) {
  if (isSavingFieldProp.value || savingDraft.value || isDraftField(ff)) return; // 草稿走属性编辑器写本地，不经真实实例 PATCH
  if (isReordering.value) return;
  const historyContext = captureDesignerHistoryContext();
  if (!historyContext || !canToggleInline(ff)) return;
  const formId = historyContext.formId;
  const nextInlineMark = ff.inline_mark ? 0 : 1;
  // 单横向表格守卫：拆块（块中间关闭）/ 新增块（分隔位开启）在确认与写请求前就地拒绝
  if (!inlineLayoutAllowsField(ff.id, (field) => ({ ...field, inline_mark: nextInlineMark }))) {
    ElMessage.error(INLINE_TABLE_LIMIT_MESSAGE);
    return;
  }
  try {
    await confirmFormChange();
    if (!isCurrentDesignerHistoryContext(historyContext) || isReordering.value) return;
    await protectedApi.put(
      `/api/form-fields/${ff.id}/binding-profile`,
      buildInstanceOnlyProfileCommand({ instance: { inline_mark: nextInlineMark } }),
    );
    api.invalidateCache(`/api/forms/${formId}/fields`);
    // 写成功先失效缓存；session 已变则停止 UI 提交（缓存已为下次加载准备好）。
    if (!isCurrentDesignerHistoryContext(historyContext)) return;
    if (isReordering.value) {
      const sourceField = formFields.value.find((field) => field.id === ff.id) || ff;
      const updatedField = { ...sourceField, inline_mark: nextInlineMark };
      syncSelectedField(updatedField, { syncEditor: false });
      if (selectedFieldId.value === ff.id) editProp.inline_mark = nextInlineMark;
      return;
    }
    await loadFormFields(formId);
    if (!isCurrentDesignerHistoryContext(historyContext)) return;
    if (selectedFieldId.value === ff.id && !isFieldPropDirty.value) {
      const refreshed = formFields.value.find((item) => item.id === ff.id);
      if (refreshed) selectField(refreshed);
    }
  } catch (e) {
    if (!isDesignCancellation(e)) ElMessage.error(e.message);
  }
}

const selectedFieldId = ref(null);
const editProp = reactive({
  label: '',
  variable_name: '',
  field_type: '文本',
  integer_digits: null,
  decimal_digits: null,
  date_format: null,
  checkbox_label: null,
  codelist_id: null,
  unit_id: null,
  default_value: '',
  inline_mark: 0,
  bg_color: null,
  text_color: null,
  label_bold: 1,
  label_font_size: 'default',
});
const fieldPropBaseline = ref(null);
const isSavingFieldProp = ref(false);
// 属性编辑器整体锁定：原生色块 <button> 不受 el-form :disabled 约束，需单独绑定
const propEditorBusy = computed(() => designerHistory.busy.value || savingDraft.value || isSavingFieldProp.value);
let isHydratingFieldProp = false;
let labelOidSession = buildLabelOidSession();
let fieldPropSaveSession = 0;
const fieldPropProjectId = ref(props.projectId);
let lastHydratedFieldPropDraftKey = '';
const designerFieldTypes = [
  '文本',
  '数值',
  '日期',
  '日期时间',
  '时间',
  '单选',
  '多选',
  '单选（纵向）',
  '多选（纵向）',
  '复选',
  '标签',
];
const designerAvailableFieldTypes = computed(() =>
  buildFieldTypeOptions(designerFieldTypes, projectDbType.value, editProp.field_type)
);
const BG_COLOR_OPTIONS = [
  { value: null, label: '默认' },
  { value: 'A6A6A6', label: '灰色' },
  { value: '0070C0', label: '蓝色' },
  { value: 'E3F2FD', label: '浅蓝' },
  { value: 'E8F5E9', label: '浅绿' },
  { value: 'FFE0B2', label: '浅橙' },
];
const TEXT_COLOR_OPTIONS = [
  { value: 'A6A6A6', label: '灰色' },
  { value: '0070C0', label: '蓝色' },
  { value: 'E3F2FD', label: '浅蓝' },
  { value: 'E8F5E9', label: '浅绿' },
  { value: 'FFE0B2', label: '浅橙' },
];
const customBgColorInput = ref(''),
  customTextColorInput = ref('');

watch(
  () => editProp.field_type,
  (newType) => {
    Object.assign(editProp, syncFieldTypeSpecificProps(editProp, newType, DATE_FORMAT_OPTIONS, DEFAULT_DATE_FORMATS));
  },
);

// 日期类型下清空格式选择（Element Plus 清除 emits undefined）立即归一为类型默认值，
// 避免快照/草稿携带 undefined 与候选快照比较时产生幻影共享更新（DEC2 基线一致）。
watch(
  () => editProp.date_format,
  (value) => {
    if (!DATE_FORMAT_OPTIONS[editProp.field_type]) return;
    const normalized = normalizeDateFormat(editProp.field_type, value, DATE_FORMAT_OPTIONS, DEFAULT_DATE_FORMATS);
    if (normalized !== value) editProp.date_format = normalized;
  },
);

// 字段类型切换（仅用户选择触发）：标签 OID 由系统托管，切入/切出时迁移 OID
function onDesignerFieldTypeChange(nextType) {
  const field = getSelectedFormField();
  const inlineAllowed = canToggleInline({ ...field, field_definition: { field_type: nextType } });
  const nextInlineMark = inlineAllowed && inlineLayoutRollback
    ? inlineLayoutRollback.editor.inline_mark
    : editProp.inline_mark;
  if (!inlineLayoutAllowsEditorState(field.id, { ...editProp, field_type: nextType, inline_mark: nextInlineMark })) {
    ElMessage.error(INLINE_TABLE_LIMIT_MESSAGE);
    return;
  }
  rememberInlineLayoutChange(nextType);
  const next = applyLabelOidTransition({
    variableName: editProp.variable_name,
    session: labelOidSession,
    previousType: editProp.field_type,
    nextType,
    generateVariableName: genFieldVarName,
  });
  labelOidSession = next.session;
  editProp.variable_name = next.variableName;
  editProp.field_type = nextType;
  editProp.inline_mark = inlineAllowed ? nextInlineMark : 0;
  if (inlineAllowed) inlineLayoutRollback = null;
}

function getSelectedFormField(fieldId = selectedFieldId.value) {
  if (!fieldId) return null;
  return formFields.value.find((f) => f.id === fieldId) || null;
}

function normalizeEditorDefaultValue() {
  if (!isDefaultValueSupported(editProp.field_type, Boolean(editProp.inline_mark))) return null;
  return normalizeDefaultValue(editProp.default_value, !editProp.inline_mark) || null;
}

function currentEditorPropState() {
  const ff = getSelectedFormField();
  if (!ff || ff.is_log_row || selectedFieldId.value === DRAFT_FIELD_ID) return null;
  const normalizedFieldType = editProp.field_type || null;
  const normalizedCheckboxLabel = normalizedFieldType === '复选' ? (editProp.checkbox_label ?? null) : null;
  const normalizedCodelistId = isChoiceField(normalizedFieldType) ? editProp.codelist_id : null;
  const normalizedUnitId = ['文本', '数值'].includes(normalizedFieldType) ? (editProp.unit_id ?? null) : null;
  return {
    label_override: ff.label_override ?? null,
    default_value: normalizeEditorDefaultValue(),
    bg_color: editProp.bg_color ?? null,
    text_color: editProp.text_color ?? null,
    label_bold: editProp.label_bold ? 1 : 0,
    label_font_size: editProp.label_font_size === 'default' ? null : editProp.label_font_size,
    fd: {
      label: editProp.label ?? null,
      variable_name: editProp.variable_name ?? null,
      field_type: normalizedFieldType,
      integer_digits: normalizedFieldType !== '数值' ? null : editProp.integer_digits,
      decimal_digits: normalizedFieldType !== '数值' ? null : editProp.decimal_digits,
      date_format: !DATE_FORMAT_OPTIONS[normalizedFieldType]
        ? null
        : normalizeDateFormat(normalizedFieldType, editProp.date_format, DATE_FORMAT_OPTIONS, DEFAULT_DATE_FORMATS),
      checkbox_label: normalizedCheckboxLabel,
      codelist_id: normalizedCodelistId,
      unit_id: normalizedUnitId,
    },
  };
}

function syncFieldPropBaselineFromEditor() {
  fieldPropBaseline.value = selectedFieldId.value === DRAFT_FIELD_ID ? null : currentEditorPropState();
  fieldPropDesignBaseline = cloneDesignState(fieldsDesignSnapshot);
}

const isFieldPropDirty = computed(() => {
  if (!selectedFieldId.value || selectedFieldId.value === DRAFT_FIELD_ID) return false;
  if (!fieldPropBaseline.value) return false;
  const currentState = currentEditorPropState();
  return Boolean(currentState && !sameFieldPropState(fieldPropBaseline.value, currentState));
});

function applyCustomBgColor() {
  const raw = String(customBgColorInput.value ?? '').trim();
  if (!raw) {
    editProp.bg_color = null;
    return;
  }
  const normalized = normalizeHexColorInput(raw);
  if (!normalized) return;
  customBgColorInput.value = normalized;
  editProp.bg_color = normalized;
}

function applyCustomTextColor() {
  const raw = String(customTextColorInput.value ?? '').trim();
  if (!raw) {
    editProp.text_color = null;
    return;
  }
  const normalized = normalizeHexColorInput(raw);
  if (!normalized) return;
  customTextColorInput.value = normalized;
  editProp.text_color = normalized;
}

function syncSelectedField(updatedField, { syncEditor = true } = {}) {
  if (!updatedField) return;
  formFields.value = formFields.value.map((f) => (f.id === updatedField.id ? updatedField : f));
  if (syncEditor && selectedFieldId.value === updatedField.id) selectField(updatedField);
}

function buildFieldPropSnapshot(fieldId = selectedFieldId.value) {
  if (!fieldId) return null;
  return {
    fieldId,
    projectId: fieldPropProjectId.value,
    label: editProp.label,
    variable_name: editProp.variable_name,
    field_type: editProp.field_type,
    integer_digits: editProp.integer_digits,
    decimal_digits: editProp.decimal_digits,
    date_format: editProp.date_format,
    checkbox_label: editProp.checkbox_label,
    codelist_id: editProp.codelist_id,
    unit_id: editProp.unit_id,
    default_value: editProp.default_value,
    inline_mark: editProp.inline_mark,
    bg_color: editProp.bg_color,
    text_color: editProp.text_color,
    label_bold: editProp.label_bold ? 1 : 0,
    label_font_size: editProp.label_font_size === 'default' ? null : editProp.label_font_size,
  };
}

function getFieldPropSnapshotKey(snapshot = buildFieldPropSnapshot()) {
  return snapshot ? JSON.stringify(snapshot) : '';
}

function resetFieldPropAutoSaveState({ preserveEditor = false } = {}) {
  fieldPropSaveSession += 1;
  isSavingFieldProp.value = false;
  fieldPropBaseline.value = null;
  selectedDefinitionId.value = null;
  candidateOid.value = null;
  candidateBeforeDefinition = null;
  labelOidSession = buildLabelOidSession();
  inlineLayoutRollback = null;
  if (!preserveEditor) {
    designerEditGeneration += 1;
    selectedFieldId.value = null;
    Object.assign(editProp, {
      label: '',
      variable_name: '',
      field_type: '文本',
      integer_digits: null,
      decimal_digits: null,
      date_format: null,
      checkbox_label: null,
      codelist_id: null,
      unit_id: null,
      default_value: '',
      inline_mark: 0,
      bg_color: null,
      text_color: null,
      label_bold: 1,
      label_font_size: 'default',
    });
    customBgColorInput.value = '';
    customTextColorInput.value = '';
    lastHydratedFieldPropDraftKey = '';
  }
}

// R5：目标为当前定义时按「除本表单外还有其他表单」确认（阈值 1，行为不变）；
// 目标为候选定义时只要被其他任一表单引用即确认（阈值 0）。
// （数据库唯一索引 uq_form_field 保证同表单不会双绑定同一定义，行数=去重表单数）
async function confirmFieldReferenceImpact(definitionId, { includesCurrentForm = true } = {}) {
  if (!definitionId) return true;
  const refs = await api.get(`/api/field-definitions/${definitionId}/references`);
  if (countDistinctForms(refs) <= (includesCurrentForm ? 1 : 0)) return true;
  const msg = formatFieldImpactMessage(refs, { max: 5, sep: '、' });
  await ElMessageBox.confirm(`修改将影响以下表单：\n${msg}\n确认修改？`, '影响提醒', { type: 'warning' });
  return true;
}

async function saveSelectedFieldProp() {
  if (designerHistory.busy.value || isSavingFieldProp.value) return false;
  if (!selectedFieldId.value || selectedFieldId.value === DRAFT_FIELD_ID || !isFieldPropDirty.value) return true;
  const ff = getSelectedFormField();
  if (!ff) return false;
  // 标签 OID 由系统托管：空/非法（历史数据）时换成占位值，避免 OID 校验阻塞保存
  if (editProp.field_type === '标签') {
    editProp.variable_name = ensureLabelVariableName(editProp.variable_name, genFieldVarName);
  }
  const snapshot = buildFieldPropSnapshot();
  let sessionId = null;
  isSavingFieldProp.value = true;
  try {
    if (isChoiceField(snapshot.field_type) && !snapshot.codelist_id) {
      ElMessage.warning('单选/多选字段必须选择选项字典');
      return false;
    }
    if (
      isMultiselectFieldType(snapshot.field_type) &&
      !allowsMultiselect(projectDbType.value)
    ) {
      ElMessage.warning('当前项目数据库类型为「其他」，不支持「多选」/「多选（纵向）」字段类型');
      return false;
    }
    if (
      !['标签', '日志行'].includes(snapshot.field_type) &&
      !isValidRequiredOid(snapshot.variable_name)
    ) {
      ElMessage.warning(OID_ERROR);
      return false;
    }
    // 赛美斯手工 OID 长度：候选绑定未改动按候选 OID 豁免（与命令决策同一判据），
    // 否则与打开编辑器/上次保存成功时的基线比较；标签/日志行 OID 由系统托管，豁免
    if (!['标签', '日志行'].includes(snapshot.field_type)) {
      const oidLengthBaseline =
        selectedDefinitionId.value != null && candidateOid.value != null
          ? candidateOid.value
          : fieldPropBaseline.value?.fd?.variable_name ?? null;
      const oidLengthError = editedOidLengthError({
        dbType: projectDbType.value,
        kind: 'field',
        candidate: snapshot.variable_name,
        baseline: oidLengthBaseline,
      });
      if (oidLengthError) {
        ElMessage.warning(oidLengthError);
        return false;
      }
    }
    // 手输 OID 命中其他现有定义但未明确点击候选：阻止并提示（后端唯一约束兜底）
    const oidConflict = findOidConflict(
      fieldDefs.value.filter(isVisibleInFieldLibrary),
      snapshot.variable_name,
      ff.field_definition_id,
    );
    if (oidConflict && selectedDefinitionId.value !== oidConflict.id) {
      ElMessage.warning('该OID已在字段库中存在，请从候选中选择或修改OID');
      return false;
    }
    // 影响确认与保存共用冻结的定义决策参数，弹窗期间重选不能改变实际写入目标。
    const commandArgs = buildSelectedFieldCommandArgs(ff, snapshot);
    const candidateBeforePayload = candidateBeforeDefinition ? { ...candidateBeforeDefinition } : null;
    const sharedWriteTarget = resolveSharedWriteTarget(commandArgs);
    await confirmFieldReferenceImpact(sharedWriteTarget, {
      includesCurrentForm: sharedWriteTarget === ff.field_definition_id,
    });
    fieldPropSaveSession += 1;
    sessionId = fieldPropSaveSession;
    await saveFieldProp(snapshot, sessionId, commandArgs, candidateBeforePayload);
    if (
      selectedFieldId.value === snapshot.fieldId &&
      sameFieldPropState(buildFieldPropSnapshot(), snapshot)
    ) {
      syncFieldPropBaselineFromEditor();
    }
    ElMessage.success('已保存');
    return true;
  } catch (e) {
    if (e === 'cancel' || e === 'close') return false;
    if (e?.message === INLINE_TABLE_LIMIT_MESSAGE) {
      restoreInlineLayoutChange();
      // 只恢复本次布局切换及依赖值，名称/颜色等其他输入不重载、不记成功。
      const persisted = getSelectedFormField();
      if (persisted) editProp.inline_mark = persisted.inline_mark || 0;
      ElMessage.error(INLINE_TABLE_LIMIT_MESSAGE);
      return false;
    }
    ElMessage.error(e.message || '字段属性保存失败');
    return false;
  } finally {
    if (sessionId == null || sessionId === fieldPropSaveSession) isSavingFieldProp.value = false;
  }
}

function cancelSelectedFieldProp() {
  if (isSavingFieldProp.value || !selectedFieldId.value || selectedFieldId.value === DRAFT_FIELD_ID) return;
  const ff = getSelectedFormField();
  if (ff) selectField(ff);
}

async function resolveFieldPropLeave({ resetOptions = {}, actionText = '关闭' } = {}) {
  if (isSavingFieldProp.value) return false;
  if (!isFieldPropDirty.value) return true;
  try {
    await ElMessageBox.confirm(`字段属性修改尚未保存，保存或取消后将继续${actionText}。`, '字段属性未保存', {
      confirmButtonText: '保存',
      cancelButtonText: '取消',
      distinguishCancelAndClose: true,
      type: 'warning',
    });
    return await saveSelectedFieldProp();
  } catch (e) {
    if (e === 'cancel') {
      resetFieldPropAutoSaveState(resetOptions);
      return true;
    }
    return false;
  }
}

const currentFieldPropDraftKey = computed(() => getFieldPropSnapshotKey());

watch(currentFieldPropDraftKey, (draftKey) => {
  if (!draftKey || isHydratingFieldProp || draftKey === lastHydratedFieldPropDraftKey) return;
  // 草稿态：编辑只写本地草稿对象，不入队、不发自动保存请求。
  if (selectedFieldId.value === DRAFT_FIELD_ID) {
    applyEditorToDraft();
    lastHydratedFieldPropDraftKey = draftKey;
  }
});

function selectField(ff, { fromSave = false } = {}) {
  if (isSavingFieldProp.value && !fromSave) return;
  if (isDraftField(ff)) draftDesignBaseline = cloneDesignState(fieldsDesignSnapshot);
  inlineLayoutRollback = null;
  labelOidSession = buildLabelOidSession(resolveLabelOidSeedDefinition(ff));
  isHydratingFieldProp = true;
  designerEditGeneration += 1;
  selectedFieldId.value = ff.id;
  selectedDefinitionId.value = null;
  candidateOid.value = null;
  candidateBeforeDefinition = null;
  if (ff.is_log_row) {
    Object.assign(editProp, {
      label: '以下为log行',
      variable_name: '',
      field_type: '日志行',
      integer_digits: null,
      decimal_digits: null,
      date_format: null,
      checkbox_label: null,
      codelist_id: null,
      unit_id: null,
      default_value: '',
      inline_mark: 0,
      bg_color: null,
      text_color: null,
      label_bold: 1,
      label_font_size: 'default',
    });
    customBgColorInput.value = '';
    customTextColorInput.value = '';
    fieldPropBaseline.value = null;
    lastHydratedFieldPropDraftKey = '';
    isHydratingFieldProp = false;
    return;
  }
  const fd = ff.field_definition;
  if (!fd) {
    fieldPropBaseline.value = null;
    lastHydratedFieldPropDraftKey = '';
    isHydratingFieldProp = false;
    return;
  }
  Object.assign(editProp, {
    label: fd.label || '',
    variable_name: fd.variable_name || '',
    field_type: fd.field_type || '文本',
    integer_digits: fd.integer_digits ?? null,
    decimal_digits: fd.decimal_digits ?? null,
    date_format: fd.date_format ?? null,
    checkbox_label: fd.checkbox_label ?? null,
    codelist_id: fd.codelist_id ?? null,
    unit_id: fd.unit_id ?? null,
    default_value: ff.default_value || '',
    inline_mark: ff.inline_mark || 0,
    bg_color: ff.bg_color || null,
    text_color: ff.text_color || null,
    label_bold: ff.label_bold === 0 ? 0 : 1,
    label_font_size: ff.label_font_size || 'default',
  });
  // 同步归一类型专属属性：让异步 flush:pre 的 field_type watcher 变成幂等空操作，
  // 避免基线快照之后再改写 editProp 造成假脏态。
  Object.assign(editProp, syncFieldTypeSpecificProps(editProp, editProp.field_type, DATE_FORMAT_OPTIONS, DEFAULT_DATE_FORMATS));
  customBgColorInput.value = ff.bg_color && !BG_COLOR_OPTIONS.some((o) => o.value === ff.bg_color) ? ff.bg_color : '';
  customTextColorInput.value =
    ff.text_color && !TEXT_COLOR_OPTIONS.some((o) => o.value === ff.text_color) ? ff.text_color : '';
  lastHydratedFieldPropDraftKey = getFieldPropSnapshotKey(buildFieldPropSnapshot(ff.id));
  syncFieldPropBaselineFromEditor();
  isHydratingFieldProp = false;
}

// 组装 binding-profile 请求的编辑态：9 个可编辑键 + 结构键来自快照，
// required / label_override / help_text 取请求发起时的实例值，默认值按类型归一。
function buildFieldSaveEditorState(snapshot, ff) {
  const supportsDefaultValue = isDefaultValueSupported(snapshot.field_type, Boolean(snapshot.inline_mark));
  const normalizedDefaultValue = supportsDefaultValue
    ? normalizeDefaultValue(snapshot.default_value, !snapshot.inline_mark)
    : null;
  return {
    variable_name: snapshot.variable_name,
    label: snapshot.label,
    field_type: snapshot.field_type,
    integer_digits: snapshot.integer_digits,
    decimal_digits: snapshot.decimal_digits,
    date_format: snapshot.date_format,
    checkbox_label: snapshot.checkbox_label ?? null,
    codelist_id: snapshot.codelist_id,
    unit_id: snapshot.unit_id ?? null,
    required: ff.required ?? 0,
    label_override: ff.label_override ?? null,
    help_text: ff.help_text ?? null,
    default_value: normalizedDefaultValue,
    inline_mark: snapshot.inline_mark ? 1 : 0,
    bg_color: snapshot.bg_color ?? null,
    text_color: snapshot.text_color ?? null,
    label_bold: snapshot.label_bold,
    label_font_size: snapshot.label_font_size,
  };
}

// 记录属性保存的撤销/重做条目：回放命令按正向保存实际写过的部分重建
//（fork / 换绑含纯引用 / 共享更新），fork-redo 的分叉 id 变化回写历史栈。
function recordFieldPropSaveHistory(historyContext, replay) {
  const {
    propEditFieldId,
    originalDefinitionId,
    originalDefinitionOid,
    candidateBeforePayload,
    beforePropState,
    afterPropState,
    command,
    writtenDefinitionId,
  } = replay;
  if (!afterPropState || !beforePropState || sameFieldPropState(beforePropState, afterPropState)) return;
  const isFork = command.definition_operation.operation === 'create_or_restore';
  // 换绑按绑定模式判定：纯引用（none + existing）也记录为「换绑字段」，
  // 回放时按 definitionUpdated 只恢复绑定 + 实例，不再无条件重写共享定义
  const isRebind = command.binding.mode === 'existing';
  const definitionUpdated = command.definition_operation.operation === 'update_shared';
  recordDesignerHistory(historyContext, {
    label: isFork ? 'OID 分叉' : isRebind ? '换绑字段' : '编辑属性',
    ids: { ffId: propEditFieldId, fdId: writtenDefinitionId, origFdId: originalDefinitionId },
    undo: async (ids) => {
      const undoCommand = buildFieldPropReplayCommand({
        entryType: isFork ? 'fork-undo' : isRebind ? 'rebind-undo' : 'shared',
        writtenDefinitionId: ids.fdId,
        originalDefinitionId: ids.origFdId,
        originalDefinitionOid,
        candidateBeforePayload,
        definitionUpdated,
        snapshot: beforePropState,
      });
      const replayResult = await replayBindingProfile(historyContext, ids.ffId, undoCommand);
      if (replayResult?.cleanup?.retained_in_use) {
        ElMessage.warning('字段定义已被其他表单引用，已保留定义');
      }
    },
    redo: async (ids, { remapId }) => {
      const redoCommand = buildFieldPropReplayCommand({
        entryType: isFork ? 'fork-redo' : isRebind ? 'rebind-redo' : 'shared',
        writtenDefinitionId: ids.fdId,
        originalDefinitionId: ids.origFdId,
        originalDefinitionOid,
        definitionUpdated,
        snapshot: afterPropState,
      });
      const replayResult = await replayBindingProfile(historyContext, ids.ffId, redoCommand);
      if (isFork && replayResult?.final_definition_id != null) {
        remapId(ids.fdId, replayResult.final_definition_id);
      }
    },
  });
}

// 保存落库后的本地收敛：失效缓存、重载列表（失败/跳过时用接口返回原位替换）、
// 仍选中且编辑器与提交快照一致时清候选状态并按落库行重建编辑器与标签 OID 会话。
// 返回 false 表示设计器上下文已变更，调用方不得再记录历史。
async function reconcileAfterFieldPropSave({ formId, projectId, propEditFieldId, historyContext, ff, result, snapshot }) {
  api.invalidateCache(`/api/forms/${formId}/fields`);
  api.invalidateCache(`/api/projects/${projectId}/field-definitions`);
  refreshKey.value++;
  let reloaded = false;
  if (!isReordering.value) {
    try {
      reloaded = await loadFormFields();
    } catch {
      ElMessage.warning('字段已保存，但列表刷新失败，请稍后刷新查看');
    }
  }
  if (!reloaded && isCurrentDesignerHistoryContext(historyContext) && result.form_field) {
    const savedField = { ...ff, ...result.form_field };
    formFields.value = formFields.value.map((field) => (field.id === propEditFieldId ? savedField : field));
  }
  if (!isCurrentDesignerHistoryContext(historyContext)) return false;
  if (
    selectedFieldId.value === propEditFieldId &&
    sameFieldPropState(buildFieldPropSnapshot(), snapshot)
  ) {
    selectedDefinitionId.value = null;
    candidateOid.value = null;
    candidateBeforeDefinition = null;
    // 无条件按落库结果重建编辑器与标签 OID 会话：保存期间编辑器已锁定（与快照一致），
    // 跳过重建会让换绑后的 labelOidSession 停留在原定义，后续类型切换会误分叉
    const fresh = formFields.value.find((f) => f.id === propEditFieldId);
    if (fresh) selectField(fresh, { fromSave: true });
  }
  return true;
}

async function saveFieldProp(snapshot, sessionId, commandArgs, candidateBeforePayload) {
  if (designerHistory.busy.value) return false;
  if (!snapshot?.fieldId) return;
  if (sessionId !== fieldPropSaveSession) throw new Error('字段属性保存上下文已变更');
  const historyContext = captureDesignerHistoryContext();
  const ff = formFields.value.find((f) => f.id === snapshot.fieldId);
  const formId = historyContext?.formId;
  const projectId = snapshot.projectId;
  if (!ff || !formId || projectId !== fieldPropProjectId.value) throw new Error('字段属性保存上下文已变更');
  if (isChoiceField(snapshot.field_type) && !snapshot.codelist_id)
    throw new Error('单选/多选字段必须选择选项字典');
  const propEditFieldId = ff.id;
  let originalDefinitionId = ff.field_definition_id;
  let originalDefinitionOid = ff.field_definition?.variable_name ?? null;
  let beforePropState = snapshotFieldPropState(ff);
  const editorState = buildFieldSaveEditorState(snapshot, ff);
  // 一次原子请求：共享更新（仅当定义真的变了）/ 纯绑定 / OID 分叉 + 实例更新；
  // 与 saveSelectedFieldProp 的影响确认用同一组参数（DEC3），中间无 await、候选状态一致
  const command = buildBindingProfileCommand({
    ...commandArgs,
    editorState,
  });
  // 单横向表格守卫：按提交终态（标记 + 提交类型归一）预检实际落库布局
  if (!inlineLayoutAllowsEditorState(propEditFieldId, editorState)) {
    throw new Error(INLINE_TABLE_LIMIT_MESSAGE);
  }
  const result = await protectedApi.put(`/api/form-fields/${propEditFieldId}/binding-profile`, command, {
    baseline: fieldPropDesignBaseline,
    historyContext,
    onAccepted: ({ before }) => {
      const actualBefore = before.fields?.find((field) => field.id === propEditFieldId);
      if (!actualBefore) return;
      originalDefinitionId = actualBefore.field_definition_id;
      originalDefinitionOid = actualBefore.field_definition?.variable_name ?? null;
      beforePropState = snapshotFieldPropState(actualBefore);
      const targetId = command.definition_operation?.update_shared?.target_definition_id;
      if (targetId != null)
        candidateBeforePayload = buildDefinitionPayload(
          before.definitions?.find((definition) => definition.id === targetId) ||
            before.fields?.find((field) => field.field_definition_id === targetId)?.field_definition,
        );
    },
  });
  if (sessionId !== fieldPropSaveSession) return;
  const afterPropState = snapshotFieldPropState(
    result.form_field || { ...ff, field_definition: result.field_definition || ff.field_definition },
  );
  recordFieldPropSaveHistory(historyContext, {
    propEditFieldId,
    originalDefinitionId,
    originalDefinitionOid,
    candidateBeforePayload,
    beforePropState,
    afterPropState,
    command,
    writtenDefinitionId: result.final_definition_id ?? originalDefinitionId,
  });
  await reconcileAfterFieldPropSave({
    formId,
    projectId,
    propEditFieldId,
    historyContext,
    ff,
    result,
    snapshot,
  });
}

// 把当前属性编辑器的值不可变地写回本地草稿对象（含 field_definition 与实例属性）。
function applyEditorToDraft() {
  const draft = formFields.value.find(isDraftField);
  if (!draft) return;
  const updated = {
    ...draft,
    default_value: editProp.default_value || '',
    inline_mark: editProp.inline_mark || 0,
    bg_color: editProp.bg_color || null,
    text_color: editProp.text_color || null,
    label_bold: editProp.label_bold ? 1 : 0,
    label_font_size: editProp.label_font_size === 'default' ? null : editProp.label_font_size,
    field_definition: {
      ...draft.field_definition,
      label: editProp.label,
      variable_name: editProp.variable_name,
      field_type: editProp.field_type,
      integer_digits: editProp.integer_digits,
      decimal_digits: editProp.decimal_digits,
      date_format: editProp.date_format,
      checkbox_label: editProp.checkbox_label ?? null,
      codelist_id: editProp.codelist_id,
      unit_id: editProp.unit_id ?? null,
    },
  };
  formFields.value = formFields.value.map((f) => (isDraftField(f) ? updated : f));
}

// 仅移除本地草稿，不发任何请求；若草稿正被选中则清空编辑器。
function removeDraftFromState() {
  if (savingDraft.value || isSavingFieldProp.value) return;
  formFields.value = formFields.value.filter((f) => !isDraftField(f));
  if (selectedFieldId.value === DRAFT_FIELD_ID) resetFieldPropAutoSaveState();
}

// 存在未保存草稿时切换/新建前的统一确认：保存 / 丢弃 / 取消。
// 返回 true 表示可继续后续动作（已保存或已丢弃），false 表示取消。
async function confirmDiscardDraft() {
  if (!hasDraft.value) return true;
  let action = 'save';
  try {
    await ElMessageBox.confirm('有未保存的新增字段草稿，是否先保存？', '未保存草稿', {
      confirmButtonText: '保存',
      cancelButtonText: '丢弃',
      distinguishCancelAndClose: true,
      type: 'warning',
    });
  } catch (e) {
    action = e === 'cancel' ? 'discard' : 'abort';
  }
  if (action === 'save') return await saveDraftField();
  if (action === 'discard') {
    removeDraftFromState();
    return true;
  }
  return false;
}

async function newField() {
  if (designerHistory.busy.value || isReordering.value || savingDraft.value) return;
  if (!selectedForm.value) return;
  const canLeaveFieldProp = await resolveFieldPropLeave({ actionText: '新建字段' });
  if (!canLeaveFieldProp) return;
  // 从表单属性视图新建草稿字段时，先处理未保存的表单属性（镜像 onSelectFieldClick）
  if (!selectedFieldId.value) {
    const canLeaveFormProp = await resolveFormPropLeave({ actionText: '新建字段' });
    if (!canLeaveFormProp) return;
  }
  const historyContext = captureDesignerHistoryContext();
  if (hasDraft.value) {
    const proceed = await confirmDiscardDraft();
    if (!isCurrentDesignerHistoryContext(historyContext)) return;
    if (!proceed) return;
  }
  const maxOrder = formFields.value.reduce((m, f) => Math.max(m, f?.order_index ?? 0), 0);
  const draft = withLabelOidSeed({
    id: DRAFT_FIELD_ID,
    __draft: true,
    form_id: historyContext.formId,
    field_definition_id: null,
    is_log_row: 0,
    order_index: maxOrder + 1,
    required: 0,
    label_override: null,
    help_text: null,
    default_value: '',
    inline_mark: 0,
    bg_color: null,
    text_color: null,
    field_definition: {
      id: DRAFT_FIELD_ID,
      label: '新字段',
      variable_name: genFieldVarName(),
      field_type: '文本',
      integer_digits: null,
      decimal_digits: null,
      date_format: null,
      checkbox_label: null,
      codelist_id: null,
      unit_id: null,
    },
  });
  formFields.value = [...formFields.value, draft];
  selectField(draft);
}

// 保存草稿：一次 field-profile 原子请求（建定义/绑定候选 + 建实例），
// 成功后移除草稿并用真实记录刷新；失败保留草稿与编辑内容。返回 true 表示保存成功。
async function saveDraftField() {
  if (designerHistory.busy.value || isReordering.value) return false;
  const draft = formFields.value.find(isDraftField);
  if (!draft) return false;
  if (savingDraft.value) return false;
  const historyContext = captureDesignerHistoryContext();
  const formId = historyContext?.formId;
  const projectId = props.projectId;
  if (!formId) return false;
  const fd = draft.field_definition || {};
  if (isChoiceField(fd.field_type) && !fd.codelist_id) {
    ElMessage.error('单选/多选字段必须选择选项字典');
    return false;
  }
  if (isMultiselectFieldType(fd.field_type) && !allowsMultiselect(projectDbType.value)) {
    ElMessage.error('当前项目数据库类型为「其他」，不支持「多选」/「多选（纵向）」字段类型');
    return false;
  }
  if (!['标签', '日志行'].includes(fd.field_type) && !isValidRequiredOid(fd.variable_name)) {
    ElMessage.warning(OID_ERROR);
    return false;
  }
  const draftVariableName =
    fd.field_type === '标签' ? ensureLabelVariableName(fd.variable_name, genFieldVarName) : fd.variable_name;
  // 赛美斯手工 OID 长度：候选绑定未改动按候选 OID 豁免，否则与草稿创建态快照比较；
  // 标签/日志行 OID 由系统托管，豁免（草稿创建基线取 __labelOidSeed，draft 定义会镜像编辑器不可作基线）
  if (!['标签', '日志行'].includes(fd.field_type)) {
    const draftOidLengthBaseline =
      selectedDefinitionId.value != null && candidateOid.value != null
        ? candidateOid.value
        : draft.__labelOidSeed?.variable_name ?? null;
    const draftOidLengthError = editedOidLengthError({
      dbType: projectDbType.value,
      kind: 'field',
      candidate: draftVariableName,
      baseline: draftOidLengthBaseline,
    });
    if (draftOidLengthError) {
      ElMessage.warning(draftOidLengthError);
      return false;
    }
  }
  // 手输 OID 命中其他现有定义但未明确点击候选：阻止并提示
  const oidConflict = findOidConflict(
    fieldDefs.value.filter(isVisibleInFieldLibrary),
    draftVariableName,
    null,
  );
  if (oidConflict && selectedDefinitionId.value !== oidConflict.id) {
    ElMessage.error('该OID已在字段库中存在，请从候选中选择或修改OID');
    return false;
  }
  if (isReordering.value) return false;
  // 单横向表格守卫：按草稿既定落位（排序后的实际顺序）预检终态布局，
  // 拒绝时不发请求、不建草稿快照之外的任何状态，草稿与其他输入原样保留
  const persistedFields = formFields.value.filter((field) => !isDraftField(field));
  const finalDraft = { ...draft, inline_mark: canToggleInline(draft) && draft.inline_mark ? 1 : 0 };
  if (!inlineLayoutAllowsFields(persistedFields, [...persistedFields, finalDraft])) {
    ElMessage.error(INLINE_TABLE_LIMIT_MESSAGE);
    return false;
  }
  const supportsDefaultValue = isDefaultValueSupported(fd.field_type, Boolean(draft.inline_mark));
  const editorState = {
    variable_name: draftVariableName,
    label: fd.label ?? '',
    field_type: fd.field_type ?? '文本',
    integer_digits: fd.integer_digits ?? null,
    decimal_digits: fd.decimal_digits ?? null,
    date_format: fd.date_format ?? null,
    checkbox_label: fd.checkbox_label ?? null,
    codelist_id: fd.codelist_id ?? null,
    unit_id: fd.unit_id ?? null,
    ...(fd.is_multi_record != null ? { is_multi_record: fd.is_multi_record } : {}),
    ...(fd.table_type != null ? { table_type: fd.table_type } : {}),
    required: draft.required ?? 0,
    label_override: draft.label_override ?? null,
    help_text: draft.help_text ?? null,
    default_value: supportsDefaultValue ? normalizeDefaultValue(draft.default_value, !draft.inline_mark) : null,
    inline_mark: draft.inline_mark ? 1 : 0,
    bg_color: draft.bg_color ?? null,
    text_color: draft.text_color ?? null,
    label_bold: draft.label_bold ?? 1,
    label_font_size: draft.label_font_size ?? null,
  };
  const command = buildFieldProfileCommand({
    editorState,
    selectedDefinitionId: selectedDefinitionId.value,
    candidateOid: candidateOid.value,
    // 比较用归一化快照（DEC2）：日期默认格式等不再产生幻影差异；
    // 恢复仍用原始快照（candidateBeforeDefinition），还原点击候选时的真实内容
    candidateDefinitionPayload: comparableDefinitionPayload(candidateBeforeDefinition),
  });
  if (Number.isInteger(draft.__draftOrderIndex)) command.order_index = draft.__draftOrderIndex;
  // 草稿内改了定义级属性 → 随保存共享更新候选定义；候选被其他表单引用时先确认（R5）
  const definitionChanged = command.definition_operation?.operation === 'update_shared';
  // 确认弹窗 await 期间用户可能经 onSelectFieldClick→丢弃草稿 清空 candidateBeforeDefinition：
  // 恢复快照必须在首个 await 前捕获，否则 undo 静默丢失定义内容恢复
  let restoreDefinitionPayload = definitionChanged ? cloneDesignState(candidateBeforeDefinition) : null;
  savingDraft.value = true;
  beginFieldMembershipMutation();
  try {
    if (definitionChanged) {
      await confirmFieldReferenceImpact(selectedDefinitionId.value, { includesCurrentForm: false });
      // 确认弹窗期间草稿可能被丢弃：不再物化已丢弃字段
      if (!hasDraft.value) return false;
    }
    const result = await protectedApi.post(`/api/forms/${formId}/field-profile`, command, {
      baseline: draftDesignBaseline,
      historyContext,
      onAccepted: ({ before }) => {
        if (!definitionChanged) return;
        const targetId = command.definition_operation.update_shared.target_definition_id;
        const actual =
          before.definitions?.find((definition) => definition.id === targetId) ||
          before.fields?.find((field) => field.field_definition_id === targetId)?.field_definition;
        if (actual) restoreDefinitionPayload = buildDefinitionPayload(actual);
      },
    });
    const createdFfId = result.form_field_id ?? result.form_field?.id;
    const createdFdId = result.final_definition_id;
    // 只有本次新建的定义才能随撤销清理；绑定既有候选时不得删除候选定义。
    const definitionCreated = Boolean(result.definition_created);
    api.invalidateCache(`/api/forms/${formId}/fields`);
    api.invalidateCache(`/api/projects/${projectId}/field-definitions`);
    // 字段库同步刷新：与 saveFieldProp 一致（草稿保存的更新要立即反映到「字段」页）
    refreshKey.value++;
    if (!isCurrentDesignerHistoryContext(historyContext)) return true;
    if (isReordering.value) return true;
    // 不再「先删草稿行再回填」：加载被会话守卫吞掉或失败时草稿行原位转正，
    // 避免保存后字段行消失 / 长时间不出现（2.10 根因 c）
    let reloaded = false;
    try {
      reloaded = await loadFormFields(formId);
    } catch {
      reloaded = false;
      ElMessage.warning('字段已保存，但列表刷新失败，请稍后刷新查看');
    }
    // 实例已提交：字段库刷新失败只提示，草稿仍须原位转正，否则可被再次保存而重复创建。
    try {
      await loadFieldDefs();
    } catch {
      ElMessage.warning('字段已保存，但字段库刷新失败，请稍后刷新查看');
    }
    if (!reloaded) {
      formFields.value = formFields.value.map((f) =>
        isDraftField(f)
          ? { ...f, id: createdFfId, field_definition_id: createdFdId ?? f.field_definition_id, __draft: false }
          : f,
      );
      const realFf = formFields.value.find((f) => f.id === createdFfId);
      if (realFf) selectField(realFf);
    } else {
      if (!isCurrentDesignerHistoryContext(historyContext)) return true;
      if (isReordering.value) return true;
      const realFf = formFields.value.find((f) => f.id === createdFfId);
      if (realFf) selectField(realFf);
    }
    // 保存即一次字段创建；撤销=删除实例+条件清理定义，重做=复用原定义或按原快照重建。
    recordDesignerHistory(historyContext, {
      label: draft.__draftOrigin === 'copy' ? '复制字段' : '新建字段',
      ids: { ffId: createdFfId, fdId: createdFdId },
      undo: async (ids) => {
        const deleteCommand = buildDeleteProfileCommand({
          cleanupDefinitionId: definitionCreated ? ids.fdId : null,
          restoreDefinitionId: restoreDefinitionPayload ? ids.fdId : null,
          restoreDefinition: restoreDefinitionPayload,
        });
        const replayResult = await replayBindingProfile(historyContext, ids.ffId, deleteCommand);
        if (replayResult?.cleanup?.retained_in_use) {
          ElMessage.warning('字段定义已被其他表单引用，已保留定义');
        }
      },
      redo: async (ids, { remapId }) => {
        // 链接候选路径（有无定义级差异都原样重放捕获命令：existing 绑定 + 可选共享更新 + 实例 upsert）；
        // 新建定义路径：重放为 create_or_restore 复用原定义。
        const redoCommand = command.binding?.mode === 'existing'
          ? command
          : {
              ...command,
              definition_operation: {
                operation: 'create_or_restore',
                create_or_restore: {
                  definition: command.definition_operation.create_or_restore.definition,
                  preferred_definition_id: ids.fdId,
                },
              },
              binding: { mode: 'operation_result' },
            };
        const redoResult = await protectedApi.post(`/api/forms/${formId}/field-profile`, redoCommand);
        remapId(ids.ffId, redoResult.form_field_id ?? redoResult.form_field?.id);
        remapId(ids.fdId, redoResult.final_definition_id ?? ids.fdId);
        await reloadAfterReplay(formId, { defs: true });
      },
    });
    return true;
  } catch (e) {
    // 业务拒绝只恢复布局切换；其他失败保留草稿，不重载、不记成功/历史。
    if (e === 'cancel' || e === 'close') return false;
    if (e?.message === INLINE_TABLE_LIMIT_MESSAGE) {
      restoreInlineLayoutChange();
      applyEditorToDraft();
    }
    ElMessage.error(e.message);
    return false;
  } finally {
    endFieldMembershipMutation();
    savingDraft.value = false;
  }
}

// 字段行点击选中入口：存在草稿且点击非草稿字段时先确认保存/丢弃。
async function onSelectFieldClick(ff) {
  if (isSavingFieldProp.value || savingDraft.value) return;
  const historyContext = captureDesignerHistoryContext();
  if (!historyContext) return;
  const currentField = formFields.value.find((field) => field.id === ff.id);
  if (!currentField) return;
  if (isDraftField(ff) || selectedFieldId.value === ff.id) {
    // 同行重按 = 放弃未保存修改（含误选候选）：从已落库行重建编辑器；
    // 保存进行中已在函数入口被 isSavingFieldProp/savingDraft 拦下，此处无竞态
    selectField(currentField);
    return;
  }
  const canLeaveFieldProp = await resolveFieldPropLeave({ actionText: '切换字段' });
  if (!isCurrentDesignerHistoryContext(historyContext)) return;
  if (!canLeaveFieldProp) return;
  // 从「表单属性」切到字段前，先处理未保存的表单属性
  if (!selectedFieldId.value) {
    const canLeaveFormProp = await resolveFormPropLeave({ actionText: '切换字段' });
    if (!isCurrentDesignerHistoryContext(historyContext)) return;
    if (!canLeaveFormProp) return;
  }
  if (hasDraft.value) {
    const proceed = await confirmDiscardDraft();
    if (!isCurrentDesignerHistoryContext(historyContext)) return;
    if (!proceed) return;
  }
  const fresh = formFields.value.find((field) => field.id === ff.id);
  if (fresh) selectField(fresh);
}

async function addLogRow() {
  if (designerHistory.busy.value || isReordering.value || savingDraft.value || isSavingFieldProp.value) return;
  if (!selectedForm.value) return;
  const historyContext = captureDesignerHistoryContext();
  if (hasDraft.value) {
    const proceed = await confirmDiscardDraft();
    if (!isCurrentDesignerHistoryContext(historyContext)) return;
    if (!proceed) return;
  }
  if (isReordering.value) return;
  const formId = historyContext.formId;
  beginFieldMembershipMutation();
  try {
    const created = await protectedApi.post(
      `/api/forms/${formId}/fields`,
      { is_log_row: 1, label_override: '以下为log行' },
      { historyContext },
    );
    api.invalidateCache(`/api/forms/${formId}/fields`);
    if (!isCurrentDesignerHistoryContext(historyContext)) return;
    if (isReordering.value) return;
    await loadFormFields(formId);
    recordDesignerHistory(historyContext, {
      label: '添加log行提示',
      ids: { ffId: created.id },
      undo: async (ids) => {
        await protectedApi.del(`/api/form-fields/${ids.ffId}`);
        await reloadAfterReplay(formId);
      },
      redo: async (ids, { remapId }) => {
        const recreated = await protectedApi.post(`/api/forms/${formId}/fields`, {
          is_log_row: 1,
          label_override: '以下为log行',
        });
        remapId(ids.ffId, recreated.id);
        await reloadAfterReplay(formId);
      },
    });
  } catch (e) {
    if (!isDesignCancellation(e)) ElMessage.error(e.message);
  } finally {
    endFieldMembershipMutation();
  }
}

// 选项字典快捷增/改：共享弹窗 CodelistQuickEditDialog 承载表单状态、校验、引用确认与缓存失效
// （codelists + field-definitions——后者为 R3 修复：设计器快改后左侧字段库 30 秒旧数据）。
// 宿主只保留开关、编辑目标与保存后的刷新/回选（afterChange）。
const showQuickAddCodelist = ref(false);
const showQuickEditCodelist = ref(false);
const quickEditCodelistId = ref(null);
const quickEditCodelistRevision = ref(null);
// R2：设计器字典/单位在途操作的完整生命周期守卫。designerEditGeneration 在字段编辑身份
// 每次变更（selectField/关闭编辑器/项目切换）递增，A→B→A 也视为新会话；字典弹窗打开时
// 快照会话，迟到回调以打开时会话为准。designerDisposed 覆盖卸载后的全部在途回调。
let designerEditGeneration = 0;
let codelistDialogEditGeneration = null;
let designerDisposed = false;
onScopeDispose(() => {
  designerDisposed = true;
});
function openQuickAddCodelist() {
  codelistDialogEditGeneration = designerEditGeneration;
  showQuickAddCodelist.value = true;
}
function openQuickEditCodelist() {
  codelistDialogEditGeneration = designerEditGeneration;
  if (!editProp.codelist_id) return;
  if (!codelists.value.some((c) => c.id === editProp.codelist_id)) return;
  quickEditCodelistId.value = editProp.codelist_id;
  quickEditCodelistRevision.value = designSeedRevision(codelists.value);
  showQuickEditCodelist.value = true;
}
// 字典快捷新增回调：弹窗仍在模态等待，但宿主 here 起还有一致重读等多个 await。发起时固定
// 项目/表单/选择会话/鉴权会话与当前编辑字段，宿主 await 结束后重查全部——字段/表单已切换
// 或会话已失效时，新字典只进原项目下拉缓存，绝不回绑到新编辑器。
async function afterCodelistDialogChange(kind, { codelist, transition, isCurrent = () => true } = {}) {
  if (kind === 'add') {
    const projectId = props.projectId;
    const formId = selectedForm.value?.id ?? null;
    const selectionSession = formSelectionSession;
    const fieldId = selectedFieldId.value;
    const editorGeneration = codelistDialogEditGeneration ?? designerEditGeneration;
    const authGeneration = getApiSessionGeneration();
    const operationCurrent = () =>
      !designerDisposed &&
      isCurrent() &&
      props.projectId === projectId &&
      (selectedForm.value?.id ?? null) === (formId ?? null) &&
      formSelectionSession === selectionSession &&
      selectedFieldId.value === fieldId &&
      designerEditGeneration === editorGeneration &&
      getApiSessionGeneration() === authGeneration;
    // F1：字典快捷新增被服务器证明后优先沿过渡边推进快照；未证明时保留旧画布，仅刷新字典下拉。
    // CL-2：候选读失败原样上抛（共享弹窗统一「已创建但刷新失败」终态）；设计器编辑会话/
    // 项目/鉴权离开一律返回 cancelled 静默收尾；只有读取成功且新字典确实在已验证列表里
    // 才回绑；外部间隙提示延迟到回退读成功后再报，读取失败/字典不可见时弃用。
    let outcome = { adopted: null, foreign: false };
    try {
      outcome = await adoptOwnTransition(transition, {
        formId,
        selectionSession,
        isCurrent: operationCurrent,
        codelistAddPolicy: true,
      });
    } catch (error) {
      if (!operationCurrent()) return { status: 'cancelled' };
      throw error;
    }
    if (!operationCurrent()) return { status: 'cancelled' };
    if (outcome.adopted?.data.codelists) {
      codelists.value = seedDesignData(outcome.adopted.data.codelists, outcome.adopted.revision);
      if (!codelists.value.some((item) => item.id === codelist.id)) return { status: 'not-visible' };
    } else {
      const pendingForeignNotice = outcome.foreign;
      try {
        await loadCodelists(projectId, operationCurrent);
      } catch (error) {
        if (!operationCurrent()) return { status: 'cancelled' };
        throw error;
      }
      if (!operationCurrent()) return { status: 'cancelled' };
      if (!codelists.value.some((item) => item.id === codelist.id)) return { status: 'not-visible' };
      if (pendingForeignNotice) ElMessage.warning(SAVED_BUT_FOREIGN_MESSAGE);
    }
    editProp.codelist_id = codelist.id;
    return { status: 'refreshed' };
  }
  await loadCodelists();
  if (selectedForm.value) {
    api.invalidateCache(`/api/forms/${selectedForm.value.id}/fields`);
    await loadFormFields();
    const updated = formFields.value.find((f) => f.id === selectedFieldId.value);
    if (updated && !isFieldPropDirty.value) selectField(updated);
  }
  refreshKey.value++;
}

const showQuickAddUnit = ref(false),
  quickUnitSymbol = ref('');
// 单位快捷新增会话：弹窗每次打开递增。取消/重开后，上一条在途响应不得关闭新弹窗、
// 清空新输入或把单位回绑到新的编辑上下文。
let quickAddUnitSession = 0;
watch(showQuickAddUnit, (visible) => {
  if (visible) quickAddUnitSession += 1;
});
async function quickAddUnit() {
  if (!quickUnitSymbol.value.trim()) return ElMessage.warning('请输入单位符号');
  const projectId = props.projectId;
  const formId = selectedForm.value?.id ?? null;
  const selectionSession = formSelectionSession;
  const fieldId = selectedFieldId.value;
  const authGeneration = getApiSessionGeneration();
  const dialogSession = quickAddUnitSession;
  const editorGeneration = designerEditGeneration;
  const operationCurrent = () =>
    !designerDisposed &&
    showQuickAddUnit.value === true &&
    props.projectId === projectId &&
    (selectedForm.value?.id ?? null) === (formId ?? null) &&
    formSelectionSession === selectionSession &&
    selectedFieldId.value === fieldId &&
    designerEditGeneration === editorGeneration &&
    quickAddUnitSession === dialogSession &&
    getApiSessionGeneration() === authGeneration;
  try {
    // F1 过渡写入：单位快捷新增响应携带服务器证明的前后标签；证明成立才推进本页快照。
    const result = await api.postWithTransitionMetadata(`/api/projects/${projectId}/units`, {
      symbol: quickUnitSymbol.value.trim(),
    });
    if (!operationCurrent()) {
      // UI 应用被放弃（弹窗/编辑上下文/会话已切换）：只失效原项目缓存。
      api.invalidateCache(`/api/projects/${projectId}/units`);
      return;
    }
    const transition = { projectId, beforeRevision: result.beforeRevision, revision: result.revision };
    const adopted = await adoptOwnTransition(transition, { formId, selectionSession });
    if (!operationCurrent()) return;
    if (adopted?.data.units) {
      units.value = seedDesignData(adopted.data.units, adopted.revision);
    } else {
      await loadUnits(projectId, operationCurrent);
    }
    if (!operationCurrent()) return;
    editProp.unit_id = result.data.id;
    showQuickAddUnit.value = false;
    quickUnitSymbol.value = '';
  } catch (e) {
    ElMessage.error(e.message);
  }
}

// 拖拽排序（表单）
const formsTableRef = ref(null),
  isFormsFiltered = computed(() => searchForm.value.trim().length > 0),
  formsReorderUrl = computed(() => `/api/projects/${props.projectId}/forms/reorder`);
const { initSortable: initFormsSortable } = useSortableTable(formsTableRef, forms, formsReorderUrl, {
  reloadFn: reloadForms,
  isFiltered: isFormsFiltered,
  renderList: filteredForms,
  saveOrder: (ids) => protectedApi.post(formsReorderUrl.value, ids, { cancelText: '放弃本次排序' }),
});
function applyForms(nextForms) {
  const selectedFormId = selectedForm.value?.id ?? null;
  forms.value = nextForms;
  if (selectedFormId != null) {
    selectedForm.value = nextForms.find((item) => item.id === selectedFormId) || null;
  }
}
const {
  editingId: editingFormId,
  editingValue: editingFormOrdinal,
  inputRef: formOrdinalInputRef,
  startEdit: startFormOrdinalEdit,
  commitEdit: commitFormOrdinalEdit,
  cancelEdit: cancelFormOrdinalEdit,
} = useOrdinalQuickEdit(forms, formsReorderUrl, {
  applyList: applyForms,
  isFiltered: isFormsFiltered,
  reloadFn: reloadForms,
  renderList: filteredForms,
  saveOrder: (ids) => protectedApi.post(formsReorderUrl.value, ids, { cancelText: '放弃本次排序' }),
});

async function ensureDesignerAuxiliaryDataLoaded({ refreshFieldDefs = false } = {}) {
  const loadSession = designerAuxiliaryLoadSession;
  const projectId = props.projectId;
  const formId = selectedForm.value?.id ?? null;
  const isStaleLoad = () =>
    loadSession !== designerAuxiliaryLoadSession ||
    projectId !== props.projectId ||
    formId !== (selectedForm.value?.id ?? null);
  if (designerAuxiliaryLoaded.value && !refreshFieldDefs) return;
  if (designerAuxiliaryLoading.value) return;
  if (refreshFieldDefs) api.invalidateCache(`/api/projects/${projectId}/field-definitions`);
  designerAuxiliaryLoading.value = true;
  designerAuxiliaryLoadError.value = '';
  try {
    const snapshot = await readProjectDesign(projectId, { formId, auxiliary: true, isCurrent: () => !isStaleLoad() });
    if (isStaleLoad()) throw new Error('项目已切换，请重新打开设计器');
    fieldsDesignSnapshot = cloneDesignState(snapshot);
    designSession.acceptLoaded(snapshot);
    fieldDefs.value = snapshot.data.definitions;
    codelists.value = seedDesignData(snapshot.data.codelists, snapshot.revision);
    units.value = seedDesignData(snapshot.data.units, snapshot.revision);
    if (!hasDraft.value && !isFieldPropDirty.value) {
      if (formId != null) formFields.value = sortFormFieldsByOrder(snapshot.data.fields);
      const selected = formFields.value.find((field) => field.id === selectedFieldId.value);
      if (selected) selectField(selected);
    }
    designerAuxiliaryLoaded.value = true;
  } catch (error) {
    if (!isStaleLoad()) designerAuxiliaryLoadError.value = error?.message || '加载失败';
    throw error;
  } finally {
    if (!isStaleLoad()) designerAuxiliaryLoading.value = false;
  }
}

// 焦点在文本输入控件内时让出 Ctrl+Z/Y 给浏览器原生撤销，避免与字段属性编辑冲突。
function isEditableTarget(target) {
  if (!target || typeof target.tagName !== 'string') return false;
  const tag = target.tagName.toUpperCase();
  return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || target.isContentEditable === true;
}
function handleHistoryKeydown(event) {
  if (!showDesigner.value) return;
  if (!(event.ctrlKey || event.metaKey)) return;
  if (isEditableTarget(event.target)) return;
  const key = (event.key || '').toLowerCase();
  if (key === 'z' && !event.shiftKey) {
    event.preventDefault();
    handleUndo();
  } else if (key === 'y' || (key === 'z' && event.shiftKey)) {
    event.preventDefault();
    handleRedo();
  }
}

onMounted(async () => {
  if (typeof window !== 'undefined') window.addEventListener('keydown', handleHistoryKeydown);
  await loadForms();
  nextTick(() => initFormsSortable());
  void migrateLegacyForceLandscape(props.projectId);
});
onBeforeUnmount(() => {
  if (typeof window !== 'undefined') window.removeEventListener('keydown', handleHistoryKeydown);
  void annotationDrag.dispose();
});
watch(
  () => props.projectId,
  async (newProjectId, previousProjectId) => {
    if (newProjectId === previousProjectId) return;
    // F1-R3：先于一切 await 递增项目票据；离开过本项目的旧复制/列表结果回调（含 A→B→A
    // 回到同一项目 id）一律失效——它们不得安装、反馈或覆盖新项目的显示。
    designerProjectTicket += 1;
    invalidateFormSelectionSession();
    const annotationFlushSucceeded = await flushAnnotationPositionSave({ cancelActiveDrag: true });
    if (!annotationFlushSucceeded) return;
    const canLeaveFieldProp = await resolveFieldPropLeave({
      resetOptions: { preserveEditor: true },
      actionText: '切换项目',
    });
    if (!canLeaveFieldProp) {
      fieldPropProjectId.value = previousProjectId;
      return;
    }
    // 防御：App 路径已走 canLeaveProject，此处补 form leave 避免未来绕过静默丢表单属性
    const canLeaveFormProp = await resolveFormPropLeave({ actionText: '切换项目' });
    if (!canLeaveFormProp) {
      fieldPropProjectId.value = previousProjectId;
      return;
    }
    fieldPropProjectId.value = newProjectId;
    designerAuxiliaryLoadSession += 1;
    designerAuxiliaryLoaded.value = false;
    designerAuxiliaryLoading.value = false;
    designerAuxiliaryLoadError.value = '';
    selectedForm.value = null;
    formFields.value = [];
    designerEditGeneration += 1;
    selectedFieldId.value = null;
    loadForms();
  },
);

async function resolveDesignerLeave({ actionText }) {
  if (designerHistory.busy.value || isReordering.value || savingDraft.value || isSavingFieldProp.value) return false;
  formSelectionAttempt += 1;
  if (hasDraft.value) {
    const proceed = await confirmDiscardDraft();
    if (!proceed) return false;
  }
  const annotationFlushSucceeded = await flushAnnotationPositionSave({ cancelActiveDrag: true });
  if (!annotationFlushSucceeded && selectedForm.value?.id) return false;
  const canLeaveFieldProp = await resolveFieldPropLeave({ resetOptions: { preserveEditor: true }, actionText });
  if (!canLeaveFieldProp) return false;
  return resolveFormPropLeave({ actionText });
}

async function canLeaveProject() {
  return resolveDesignerLeave({ actionText: '切换项目' });
}

async function canLeaveTab() {
  // Tab leave keeps FormDesignerTab mounted (lazy tabs). After a dirty-prop discard
  // with preserveEditor, baseline is cleared but editProp still holds the abandoned
  // values — rehydrate so returning to the designer does not show pseudo-discarded edits.
  const ok = await resolveDesignerLeave({ actionText: '切换标签页' });
  if (
    ok &&
    selectedFieldId.value &&
    selectedFieldId.value !== DRAFT_FIELD_ID &&
    !fieldPropBaseline.value
  ) {
    const ff = getSelectedFormField();
    if (ff) selectField(ff);
    else resetFieldPropAutoSaveState();
  }
  return ok;
}

async function handleDesignerBeforeClose(done) {
  const canLeaveFieldProp = await resolveFieldPropLeave({ actionText: '关闭设计窗口' });
  if (!canLeaveFieldProp) return;
  const canLeaveFormProp = await resolveFormPropLeave({ actionText: '关闭设计窗口' });
  if (canLeaveFormProp) {
    refreshPreviewOverrideState(renderGroupsView.value, 'main');
    done();
  }
}

async function openDesigner() {
  try {
    await ensureDesignerAuxiliaryDataLoaded({ refreshFieldDefs: true });
    syncFormPropEditor(selectedForm.value);
    showDesigner.value = true;
    refreshDesignerPreviewOverrides();
  } catch (error) {
    ElMessage.error(`设计器辅助数据加载失败：${error?.message || designerAuxiliaryLoadError.value || '未知错误'}`);
  }
}

defineExpose({
  canLeaveProject,
  canLeaveTab,
  getForms: () => forms.value,
  async selectFormById(formId) {
    if (formId == null) return;
    await loadForms();
    const target = forms.value.find((f) => f.id === formId);
    if (!target) return;
    // 单一选择权威：先完成守卫选择，再同步表格高亮。若先 setCurrentRow，
    // 同步发出的 current-change 回显会经 onFormsTableCurrentChange 抢先进入
    // selectForm，与显式调用各弹一次保存/放弃确认（浏览器中是两个叠放的
    // 「未保存草稿」弹框）。成功后回显为同 id 事件，会被 onFormsTableCurrentChange
    // 忽略；取消 / 忙碌分支由 selectForm 自行恢复原行高亮。
    await selectForm(target);
    if ((selectedForm.value?.id ?? null) === (target.id ?? null)) {
      formsTableRef.value?.setCurrentRow(target);
    }
  },
});

function openAddForm() {
  newFormCode.value = genCode('FORM');
  newFormBaselineCode.value = newFormCode.value;
  newFormDomain.value = '';
  newFormDesignBaseline = cloneDesignState(formsDesignSnapshot.value);
  showAddForm.value = true;
}
</script>

<template>
  <div class="form-designer">
    <div class="fd-formlist">
      <div class="list-toolbar">
        <el-tooltip content="新建表单" placement="top">
          <el-button type="primary" size="small" :icon="Plus" aria-label="新建表单" @click="openAddForm" />
        </el-tooltip>
        <el-button type="warning" size="small" @click="emit('import-template')">导入模板</el-button>
        <el-tooltip content="批量删除表单" placement="top">
          <el-button type="danger" size="small" :icon="Delete" aria-label="批量删除表单" :disabled="!selForms.length" @click="batchDelForms" />
        </el-tooltip>
        <el-input v-model="searchForm" placeholder="搜索表单..." clearable size="small" style="width: 180px; flex: 1 1 auto" />
      </div>
      <el-table
        ref="formsTableRef"
        :data="filteredForms"
        size="small"
        border
        highlight-current-row
        row-key="id"
        style="width: 100%"
        height="100%"
        @current-change="onFormsTableCurrentChange"
        @selection-change="(r) => (selForms = r)"
      >
        <el-table-column v-if="!isFormsFiltered" width="32"
          ><template #default
            ><span class="drag-handle" style="cursor: move; color: var(--color-text-muted)">☰</span></template
          ></el-table-column
        >
        <el-table-column type="selection" width="40" />
        <el-table-column label="序号" width="100">
          <template #default="{ row }"
            ><el-input-number
              v-if="editingFormId === row.id"
              ref="formOrdinalInputRef"
              v-model="editingFormOrdinal"
              :min="1"
              :max="filteredForms.length"
              :controls="false"
              size="small"
              style="width: 80px"
              @click.stop
              @keyup.enter.stop="commitFormOrdinalEdit"
              @keydown.esc.stop.prevent="cancelFormOrdinalEdit"
              @blur="cancelFormOrdinalEdit"
            />
            <button
              v-else
              type="button"
              style="border: none; background: transparent; padding: 0; cursor: pointer"
              @click.stop
              @dblclick.stop="startFormOrdinalEdit(row)"
            >
              <span class="ordinal-cell">{{ row.order_index }}</span>
            </button></template
          >
        </el-table-column>
        <el-table-column v-if="editMode" prop="code" label="OID" min-width="110" show-overflow-tooltip />
        <el-table-column prop="name" label="表单名称" show-overflow-tooltip />
        <el-table-column label="操作" width="120" fixed="right">
          <template #default="{ row }">
            <el-tooltip content="复制" placement="top">
              <el-button size="small" link :icon="DocumentCopy" aria-label="复制" @click.stop="copyForm(row)" />
            </el-tooltip>
            <el-tooltip content="编辑" placement="top">
              <el-button size="small" link :icon="EditPen" aria-label="编辑" @click.stop="openEditForm(row)" />
            </el-tooltip>
            <el-tooltip content="删除" placement="top">
              <el-button type="danger" size="small" link :icon="Delete" aria-label="删除" @click.stop="delForm(row)" />
            </el-tooltip>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <div class="fd-right">
      <!-- 工具栏槽位在卡片外，与左侧表单列表工具栏对齐（左表格/右预览卡顶边一致） -->
      <div class="pane-tool-slot fd-canvas-toolbar">
        <el-button v-if="selectedForm" size="small" type="primary" @click="openDesigner">设计表单</el-button>
        <el-switch
          v-if="selectedForm && editMode"
          v-model="viewMode"
          size="small"
          inline-prompt
          active-text="aCRF"
          inactive-text="eCRF"
          :active-value="'aCRF'"
          :inactive-value="'eCRF'"
        />
        <div class="fd-canvas-header-main">
          <span class="fd-canvas-form-title">{{ selectedForm?.name || '未选择表单' }}</span>
          <el-tooltip
            v-if="headerDesignNotesSummary"
            effect="dark"
            placement="bottom"
            popper-class="fd-notes-tooltip"
          >
            <template #content>
              <div class="fd-notes-tooltip-content">{{ headerDesignNotesTooltip }}</div>
            </template>
            <span class="fd-canvas-header-notes" data-test="canvas-notes-summary">{{
              headerDesignNotesSummary
            }}</span>
          </el-tooltip>
        </div>
        <span class="fd-canvas-header-count">共 {{ formFields.length }} 个字段</span>
      </div>
      <div class="fd-canvas" style="flex: 1">
        <div class="word-preview">
          <DesignerWordPreview
            v-bind="previewHandlers"
            scope="main"
            :selected-form="selectedForm"
            :groups-view="renderGroupsView"
            :landscape-mode="landscapeMode"
            :no-fields="!formFields.length"
            :show-acrf-annotations="showAcrfAnnotations"
            :show-form-oid="editMode"
          />
        </div>
      </div>
    </div>

    <el-dialog
      v-model="showDesigner"
      :before-close="handleDesignerBeforeClose"
      :close-on-click-modal="false"
      fullscreen
      class="designer-dialog"
    >
      <template #header="{ titleId, titleClass }">
        <!-- eslint-disable-next-line vuejs-accessibility/no-static-element-interactions -- blank header click returns to form props -->
        <div class="designer-dialog-header" @click="onDesignerBlankClick">
          <div class="designer-dialog-header-main">
            <span :id="titleId" :class="[titleClass, 'designer-dialog-title']">
              <span class="designer-dialog-title-prefix">设计：</span>
              <el-select
                data-test="designer-form-switch"
                class="designer-form-switch"
                size="small"
                filterable
                teleported
                :model-value="selectedForm?.id ?? undefined"
                placeholder="选择表单"
                :disabled="designerHistory.busy.value || isReordering || savingDraft"
                @change="onSwitchFormFromDropdown"
              >
                <el-option
                  v-for="f in orderedForms"
                  :key="f.id"
                  :label="f.name"
                  :value="f.id"
                />
              </el-select>
            </span>
            <el-switch
              v-if="editMode"
              v-model="viewMode"
              inline-prompt
              active-text="aCRF"
              inactive-text="eCRF"
              :active-value="'aCRF'"
              :inactive-value="'eCRF'"
            />
            <el-tooltip content="模板字段查询" placement="top" :show-after="300">
              <el-button
                v-if="editMode"
                size="small"
                data-test="designer-template-field-search"
                aria-label="模板字段查询"
                @click="emit('open-template-field-search')"
                ><el-icon aria-hidden="true"><Search /></el-icon
              ></el-button>
            </el-tooltip>
          </div>
        </div>
      </template>
      <!-- eslint-disable-next-line vuejs-accessibility/no-static-element-interactions -- blank designer click returns to form props -->
      <div class="designer-shell" :style="{ ...mainSplitStyle, ...leftSplitStyle }" @click="onDesignerBlankClick">
            <div class="designer-fields-panel">
              <div class="fd-canvas-header">
                <el-tooltip content="新建字段" placement="top" :show-after="300"
                  ><el-button
                    size="small"
                    type="primary"
                    data-test="designer-new-field"
                    aria-label="新建字段"
                    :disabled="designerHistory.busy.value || isReordering.value"
                    @click="newField"
                    ><el-icon aria-hidden="true"><Plus /></el-icon></el-button
                  ></el-tooltip
                ><el-tooltip v-if="hasDraft" content="保存新增字段" placement="top" :show-after="300"
                  ><el-button
                    size="small"
                    type="success"
                    data-test="designer-save-draft"
                    aria-label="保存新增字段"
                    :loading="savingDraft"
                    :disabled="designerHistory.busy.value"
                    @click="saveDraftField"
                    ><el-icon aria-hidden="true"><Check /></el-icon></el-button
                  ></el-tooltip
                ><el-tooltip content="添加“以下为log行”提示" placement="top" :show-after="300"
                  ><el-button
                    size="small"
                    data-test="designer-add-log-row"
                    aria-label="添加“以下为log行”提示"
                    :disabled="designerHistory.busy.value"
                    @click="addLogRow"
                    ><el-icon aria-hidden="true"><DocumentAdd /></el-icon></el-button
                  ></el-tooltip
                ><el-tooltip content="撤回" placement="top" :show-after="300"
                  ><el-button
                    size="small"
                    data-test="designer-undo"
                    aria-label="撤回"
                    :disabled="!designerHistory.canUndo.value"
                    :loading="designerHistory.busy.value"
                    @click="handleUndo"
                    ><el-icon aria-hidden="true"><RefreshLeft /></el-icon></el-button
                  ></el-tooltip
                ><el-tooltip content="恢复" placement="top" :show-after="300"
                  ><el-button
                    size="small"
                    data-test="designer-redo"
                    aria-label="恢复"
                    :disabled="!designerHistory.canRedo.value"
                    :loading="designerHistory.busy.value"
                    @click="handleRedo"
                    ><el-icon aria-hidden="true"><RefreshRight /></el-icon></el-button
                  ></el-tooltip
            ><el-tooltip content="重新载入设计（清空旧撤销/重做）" placement="top" :show-after="300"
              ><el-button
                size="small"
                data-test="designer-reload-context"
                aria-label="重新载入设计"
                :disabled="designerHistory.busy.value || isReordering || savingDraft || isSavingFieldProp"
                @click="reloadDesignerContext"
                >重新载入</el-button
              ></el-tooltip
                ><el-tooltip content="批量删除" placement="top" :show-after="300"
                  ><el-button
                    type="danger"
                    size="small"
                    data-test="designer-batch-delete"
                    aria-label="批量删除"
                    :disabled="designerHistory.busy.value || !selectedIds.length"
                    @click="batchDelete"
                    ><el-icon aria-hidden="true"><Delete /></el-icon></el-button
                  ></el-tooltip
                ><span style="color: var(--color-text-muted); font-size: 12px; margin-left: auto"
                  >共 {{ designerVisibleFields.length }} 个字段</span
                >
              </div>
              <!-- eslint-disable-next-line vuejs-accessibility/no-static-element-interactions -- blank-area click deselects field and shows form props -->
              <div class="fd-canvas-list designer-field-list" @click="onCanvasBlankClick">
                <div
                  v-for="(ff, idx) in designerVisibleFields"
                  :key="ff.id"
                  :ref="(el) => (fieldItemRefs[ff.id] = el)"
                  class="ff-item"
                  :class="{ inline: ff.inline_mark, 'ff-selected': selectedFieldId === ff.id }"
                  :draggable="!designerHistory.busy.value && !isReordering && !isFieldMembershipBusy()"
                  role="button"
                  :style="
                    (dragOverIdx === idx ? 'border-top:2px solid var(--color-primary);' : '') +
                    (ff.bg_color ? 'border-left:4px solid #' + ff.bg_color + ';' : '')
                  "
                  tabindex="0"
                  @click="onSelectFieldClick(ff)"
                  @dragstart="onDragStart(ff, $event)"
                  @dragover.prevent="onDragOver($event, idx)"
                  @dragleave="onDragLeave"
                  @drop="onDrop($event, ff.id)"
                  @keydown="handleFieldKeydown($event, ff, idx)"
                >
                  <span class="ff-select-slot"
                    ><el-checkbox
                      v-if="!isDraftField(ff)"
                      :model-value="selectedIds.includes(ff.id)"
                      size="small"
                      draggable="false"
                      @click.stop
                      @change="toggleFieldSelection(ff)"
                      ><span></span></el-checkbox
                  ></span
                  ><span class="ordinal-cell" style="width: 56px; margin-left: 2px">{{ ff._displayOrder }}</span
                  ><span class="drag-handle">⠿</span
                  ><template v-if="showAcrfAnnotations"
                    ><el-tooltip
                      v-if="ff.field_definition?.field_type !== '标签'"
                      :content="ff.field_definition?.variable_name || '\u2014'"
                      placement="top"
                      :show-after="300"
                      :disabled="!ff.field_definition?.variable_name"
                      ><span class="ff-var-name">{{ ff.field_definition?.variable_name || '' }}</span></el-tooltip
                    ><span v-else class="ff-var-name" aria-hidden="true"></span></template
                  ><span class="ff-label" :style="getFormFieldTextColorStyle(ff)">{{
                    getFormFieldListLabel(ff)
                  }}</span
                  ><el-tag v-if="isDraftField(ff)" size="small" type="success" effect="plain" style="margin-left: 4px"
                    >未保存</el-tag
                  ><el-tooltip v-if="canToggleInline(ff) && !isDraftField(ff)" content="横向表格标记"
                    ><el-button
                      size="small"
                      link
                      :type="ff.inline_mark ? 'warning' : ''"
                      draggable="false"
                      :aria-label="'切换 ' + getFormFieldDisplayLabel(ff) + ' 的横向表格标记'"
                      @click.stop="toggleInline(ff)"
                      ><el-icon aria-hidden="true"><Grid /></el-icon></el-button
                    ></el-tooltip
                  ><el-tooltip
                    v-if="!isDraftField(ff)"
                    :content="'复制 ' + getFormFieldDisplayLabel(ff)"
                    placement="top"
                    :show-after="300"
                    ><el-button
                      size="small"
                      link
                      data-test="designer-copy-field"
                      draggable="false"
                      :disabled="copyingFieldIds.has(ff.id) || designerHistory.busy.value"
                      :aria-label="'复制 ' + getFormFieldDisplayLabel(ff)"
                      @click.stop="copyFormField(ff)"
                      ><el-icon aria-hidden="true"><DocumentCopy /></el-icon></el-button
                    ></el-tooltip
                  ><el-tooltip
                    :content="'删除 ' + getFormFieldDisplayLabel(ff)"
                    placement="top"
                    :show-after="300"
                    ><el-button
                      type="danger"
                      size="small"
                      link
                      data-test="designer-delete-field"
                      draggable="false"
                      :disabled="!isDraftField(ff) && designerHistory.busy.value"
                      @click.stop="removeField(ff)"
                      ><el-icon aria-hidden="true"><Delete /></el-icon></el-button
                    ></el-tooltip>
                </div>
                <!-- eslint-disable-next-line vuejs-accessibility/no-static-element-interactions -- 末尾落点仅接收拖放事件，拖拽已有键盘排序（Ctrl+↑/↓）等价替代 -->
                <div
                  v-if="designerVisibleFields.length"
                  class="ff-drop-end"
                  :class="{ 'ff-drop-end-active': dragOverIdx === designerVisibleFields.length }"
                  @dragover.prevent="onDragOver($event, designerVisibleFields.length)"
                  @dragleave="onDragLeave"
                  @drop.stop="onDropAtListEnd($event)"
                >
                  拖到此处移至末尾
                </div>
              </div>
            </div>
          <button
            type="button"
            class="pane-v-resizer designer-left-resizer"
            aria-label="调整字段列表与属性编辑高度"
            @mousedown="startLeftSplitResize"
          ></button>
          <div class="designer-preview-pane">
              <div class="designer-section-title"><span>实时预览</span></div>
              <div class="designer-preview-viewport">
                <div class="designer-preview-stage">
                  <div class="designer-preview-page">
                    <DesignerWordPreview
                      v-bind="previewHandlers"
                      scope="designer"
                      :selected-form="selectedForm"
                      :groups-view="designerRenderGroupsView"
                      :landscape-mode="designerLandscapeMode"
                      :no-fields="!designerPreviewFields.length"
                      :show-acrf-annotations="showAcrfAnnotations"
                      :show-form-oid="editMode"
                    />
                  </div>
                </div>
              </div>
            </div>
          <button
            type="button"
            class="pane-h-resizer"
            aria-label="调整左右分栏宽度"
            @mousedown="startMainSplitResize"
          ></button>
          <div class="designer-editor-card">
            <div class="designer-section-title">{{ selectedFieldId ? '字段属性' : '表单属性' }}</div>
            <div v-if="!selectedFieldId" class="designer-editor-scroll" data-test="designer-form-property-form">
              <el-form
                :model="editFormProp"
                label-width="88px"
                size="small"
                :disabled="designerHistory.busy.value || isReordering || savingDraft || !selectedForm"
              >
                <el-form-item v-if="editMode" label="OID">
                  <el-input v-model="editFormProp.code" data-test="designer-form-property-code" :maxlength="oidMaxLength(projectDbType, 'form')" @input="editFormProp.code = toUpperAsciiOid($event)" />
                </el-form-item>
                <el-form-item label="名称">
                  <el-input v-model="editFormProp.name" data-test="designer-form-property-name" />
                </el-form-item>
                <el-form-item v-if="editMode" label="表单域">
                  <el-input v-model="editFormProp.domain" data-test="designer-form-property-domain" placeholder="可选，自由文本（如 DM / VS）" />
                </el-form-item>
                <el-form-item label="纸张方向">
                  <el-radio-group
                    v-model="editFormProp.paper_orientation"
                    data-test="designer-form-paper-orientation"
                  >
                    <el-radio label="auto">自动</el-radio>
                    <el-radio label="landscape">横向</el-radio>
                    <el-radio label="portrait">纵向</el-radio>
                  </el-radio-group>
                </el-form-item>
              </el-form>
            </div>
            <div v-else class="designer-editor-scroll">
              <div
                v-if="editProp.field_type === '日志行'"
                class="designer-readonly-hint"
                data-test="designer-log-property-readonly"
              >
                「以下为log行」为固定样式的结构提示行，不支持编辑属性。
              </div>
              <template v-else>
              <el-form
                :model="editProp"
                label-width="88px"
                size="small"
                data-test="designer-field-property-form"
                :disabled="designerHistory.busy.value || savingDraft || isSavingFieldProp"
              >
                <el-form-item v-if="editMode && !['标签', '日志行'].includes(editProp.field_type)" label="OID">
                  <!-- el-autocomplete 的 input 事件先于 update:modelValue，须用受控 setter 在模型写入点归一 -->
                  <el-autocomplete
                    :model-value="editProp.variable_name"
                    :fetch-suggestions="fetchFieldDefSuggestions"
                    :trigger-on-focus="false"
                    placeholder="输入OID搜索字段库"
                    style="width: 100%"
                    data-test="designer-field-oid-autocomplete"
                    :maxlength="oidMaxLength(projectDbType, 'field')"
                    @update:model-value="editProp.variable_name = toUpperAsciiOid($event)"
                    @select="selectAutocompleteCandidate"
                  >
                    <template #default="{ item }">
                      <div
                        class="fd-autocomplete-item"
                        :class="{ 'is-added': item.state === CANDIDATE_STATE_ADDED }"
                        :aria-disabled="item.state === CANDIDATE_STATE_ADDED"
                      >
                        <span class="fd-autocomplete-oid">{{ item.definition.variable_name }}</span>
                        <span class="fd-autocomplete-label">{{ item.definition.label }}</span>
                        <span class="fd-autocomplete-type">{{ item.definition.field_type }}</span>
                        <span v-if="item.state === CANDIDATE_STATE_CURRENT" class="fd-autocomplete-state"
                          >当前字段</span
                        >
                        <span v-else-if="item.state === CANDIDATE_STATE_ADDED" class="fd-autocomplete-state"
                          >已添加</span
                        >
                      </div>
                    </template>
                  </el-autocomplete>
                </el-form-item>
                <el-form-item label="字段标签">
                  <el-input
                    v-if="editProp.field_type === '标签'"
                    v-model="editProp.label"
                    type="textarea"
                    :autosize="{ minRows: 2, maxRows: 4 }"
                  />
                  <el-autocomplete
                    v-else
                    v-model="editProp.label"
                    :fetch-suggestions="fetchFieldDefSuggestions"
                    :trigger-on-focus="false"
                    placeholder="输入标签搜索字段库"
                    style="width: 100%"
                    data-test="designer-field-label-autocomplete"
                    @select="selectAutocompleteCandidate"
                  >
                    <template #default="{ item }">
                      <div
                        class="fd-autocomplete-item"
                        :class="{ 'is-added': item.state === CANDIDATE_STATE_ADDED }"
                        :aria-disabled="item.state === CANDIDATE_STATE_ADDED"
                      >
                        <span class="fd-autocomplete-oid">{{ item.definition.variable_name }}</span>
                        <span class="fd-autocomplete-label">{{ item.definition.label }}</span>
                        <span class="fd-autocomplete-type">{{ item.definition.field_type }}</span>
                        <span v-if="item.state === CANDIDATE_STATE_CURRENT" class="fd-autocomplete-state"
                          >当前字段</span
                        >
                        <span v-else-if="item.state === CANDIDATE_STATE_ADDED" class="fd-autocomplete-state"
                          >已添加</span
                        >
                      </div>
                    </template>
                  </el-autocomplete>
                </el-form-item>
                <el-form-item label="字段类型">
                  <el-select
                    :model-value="editProp.field_type"
                    style="width: 100%"
                    @update:model-value="onDesignerFieldTypeChange"
                  >
                    <el-option
                      v-for="t in designerAvailableFieldTypes"
                      :key="t.value"
                      :label="t.label"
                      :value="t.value"
                      :disabled="t.disabled"
                    />
                  </el-select>
                </el-form-item>
                <el-form-item v-if="editProp.field_type === '复选'" label="复选文本">
                  <el-input v-model="editProp.checkbox_label" placeholder="✔" />
                </el-form-item>
                <template v-if="editProp.field_type === '数值'">
                  <el-form-item label="整数位数"
                    ><el-input-number v-model="editProp.integer_digits" :min="1" :max="20" style="width: 100%"
                  /></el-form-item>
                  <el-form-item label="小数位数"
                    ><el-input-number v-model="editProp.decimal_digits" :min="0" :max="15" style="width: 100%"
                  /></el-form-item>
                </template>
                <el-form-item v-if="['日期', '日期时间', '时间'].includes(editProp.field_type)" label="日期格式">
                  <el-select v-model="editProp.date_format" clearable style="width: 100%">
                    <el-option
                      v-for="f in DATE_FORMAT_OPTIONS[editProp.field_type] || []"
                      :key="f"
                      :label="f"
                      :value="f"
                    />
                  </el-select>
                </el-form-item>
                <el-form-item v-if="isChoiceField(editProp.field_type)" label="字段选项">
                  <div class="choice-codelist-row">
                    <el-select
                      v-model="editProp.codelist_id"
                      class="choice-codelist-select"
                      clearable
                      filterable
                      placeholder="请选择"
                    >
                      <el-option v-for="c in codelists" :key="c.id" :label="c.name" :value="c.id" />
                    </el-select>
                    <div class="choice-codelist-actions">
                      <el-button
                        class="choice-codelist-icon-btn"
                        size="small"
                        circle
                        type="primary"
                        plain
                        :icon="Plus"
                        aria-label="新增字典"
                        title="新增字典"
                        @click="openQuickAddCodelist"
                      />
                      <el-button
                        class="choice-codelist-icon-btn"
                        size="small"
                        circle
                        type="warning"
                        plain
                        :icon="EditPen"
                        aria-label="编辑字典"
                        title="编辑字典"
                        :disabled="!editProp.codelist_id"
                        @click="openQuickEditCodelist"
                      />
                    </div>
                  </div>
                </el-form-item>
                <el-form-item v-if="['文本', '数值'].includes(editProp.field_type)" label="单位">
                  <div style="display: flex; gap: 4px">
                    <el-select
                      v-model="editProp.unit_id"
                      clearable
                      filterable
                      style="flex: 1"
                      placeholder="请选择"
                      :value-on-clear="null"
                    >
                      <el-option v-for="u in units" :key="u.id" :label="u.symbol" :value="u.id" />
                    </el-select>
                    <el-button
                      class="choice-codelist-icon-btn"
                      size="small"
                      circle
                      type="primary"
                      plain
                      :icon="Plus"
                      aria-label="新增单位"
                      title="新增单位"
                      @click="showQuickAddUnit = true"
                    />
                  </div>
                </el-form-item>
                <el-form-item
                  v-if="isDefaultValueSupported(editProp.field_type, Boolean(editProp.inline_mark))"
                  label="默认值/覆盖"
                >
                  <template #label>
                    <el-tooltip
                      :content="
                        editProp.inline_mark ? '横向表格字段支持多行默认值。' : '仅支持非表格普通字段的单行覆盖值。'
                      "
                    >
                      <span
                        >默认值 <el-icon><InfoFilled /></el-icon
                      ></span>
                    </el-tooltip>
                  </template>
                  <el-input
                    v-model="editProp.default_value"
                    :type="editProp.inline_mark ? 'textarea' : 'text'"
                    :rows="editProp.inline_mark ? 2 : undefined"
                    :placeholder="editProp.inline_mark ? '请输入多行默认值' : '请输入单行覆盖值'"
                  />
                </el-form-item>
                <el-form-item label="底纹颜色">
                  <div class="color-picker">
                    <button
                      type="button"
                      class="color-option color-option-default"
                      :class="{ 'color-selected': !editProp.bg_color && !customBgColorInput }"
                      :disabled="propEditorBusy"
                      @click="
                        editProp.bg_color = null;
                        customBgColorInput = '';
                      "
                    >
                      默认
                    </button>
                    <button
                      v-for="opt in BG_COLOR_OPTIONS.slice(1)"
                      :key="opt.value"
                      type="button"
                      class="color-option"
                      :class="{ 'color-selected': editProp.bg_color === opt.value && !customBgColorInput }"
                      :style="{ background: '#' + opt.value }"
                      :aria-label="`选择底纹颜色：${opt.label}`"
                      :title="opt.label"
                      :disabled="propEditorBusy"
                      @click="
                        editProp.bg_color = opt.value;
                        customBgColorInput = '';
                      "
                    ></button>
                    <el-input
                      v-model="customBgColorInput"
                      placeholder="自定义HEX"
                      size="small"
                      style="width: 90px; margin-left: 4px"
                      @input="applyCustomBgColor"
                    >
                      <template #prefix
                        ><span :style="customBgColorInput ? 'color:#' + customBgColorInput : ''">■</span></template
                      >
                    </el-input>
                  </div>
                </el-form-item>
                <el-form-item label="文字颜色">
                  <div class="color-picker">
                    <button
                      type="button"
                      class="color-option color-option-default"
                      :class="{ 'color-selected': !editProp.text_color && !customTextColorInput }"
                      :disabled="propEditorBusy"
                      @click="
                        editProp.text_color = null;
                        customTextColorInput = '';
                      "
                    >
                      默认
                    </button>
                    <button
                      v-for="opt in TEXT_COLOR_OPTIONS"
                      :key="opt.value"
                      type="button"
                      class="color-option"
                      :class="{ 'color-selected': editProp.text_color === opt.value && !customTextColorInput }"
                      :style="{ background: '#' + opt.value }"
                      :aria-label="`选择文字颜色：${opt.label}`"
                      :title="opt.label"
                      :disabled="propEditorBusy"
                      @click="
                        editProp.text_color = opt.value;
                        customTextColorInput = '';
                      "
                    ></button>
                    <el-input
                      v-model="customTextColorInput"
                      placeholder="自定义HEX"
                      size="small"
                      style="width: 90px; margin-left: 4px"
                      @input="applyCustomTextColor"
                    >
                      <template #prefix
                        ><span :style="customTextColorInput ? 'color:#' + customTextColorInput : ''">■</span></template
                      >
                    </el-input>
                  </div>
                </el-form-item>
                <el-form-item label="标签加粗">
                  <el-switch v-model="editProp.label_bold" :active-value="1" :inactive-value="0" />
                </el-form-item>
                <el-form-item label="标签字号">
                  <el-radio-group v-model="editProp.label_font_size" size="small">
                    <el-radio-button label="large">大</el-radio-button>
                    <el-radio-button label="default">默认</el-radio-button>
                    <el-radio-button label="small">小</el-radio-button>
                  </el-radio-group>
                </el-form-item>
              </el-form>
              </template>
            </div>
            <div class="designer-editor-actions">
              <template v-if="!selectedFieldId">
                <el-tooltip content="设计备注" placement="top" :show-after="300"
                  ><el-button
                    size="small"
                    data-test="designer-notes-button"
                    aria-label="设计备注"
                    @click="openNotesDialog"
                    ><el-icon aria-hidden="true"><Memo /></el-icon></el-button
                  ></el-tooltip
                ><span class="designer-editor-actions-spacer"></span>
                <el-button
                  size="small"
                  data-test="designer-form-property-cancel"
                  :disabled="!isFormPropDirty || designerHistory.busy.value || isReordering || savingDraft || isSavingFormProp"
                  @click="cancelFormProp"
                >
                  取消
                </el-button>
                <el-button
                  type="primary"
                  size="small"
                  data-test="designer-form-property-save"
                  :loading="isSavingFormProp"
                  :disabled="!isFormPropDirty || designerHistory.busy.value || isReordering || savingDraft || !selectedForm"
                  @click="saveFormProp"
                >
                  保存
                </el-button>
              </template>
              <template v-else-if="selectedFieldId === DRAFT_FIELD_ID">
                <span class="designer-editor-actions-spacer"></span>
                <el-button size="small" data-test="designer-draft-cancel" :disabled="savingDraft" @click="removeDraftFromState">
                  取消
                </el-button>
                <el-button
                  type="primary"
                  size="small"
                  data-test="designer-draft-save"
                  :loading="savingDraft"
                  :disabled="designerHistory.busy.value"
                  @click="saveDraftField"
                >
                  保存
                </el-button>
              </template>
              <template v-else-if="editProp.field_type !== '日志行'">
                <span class="designer-editor-actions-spacer"></span>
                <el-button
                  size="small"
                  data-test="designer-property-cancel"
                  :disabled="!isFieldPropDirty || designerHistory.busy.value || isSavingFieldProp"
                  @click="cancelSelectedFieldProp"
                >
                  取消
                </el-button>
                <el-button
                  type="primary"
                  size="small"
                  data-test="designer-property-save"
                  :loading="isSavingFieldProp"
                  :disabled="!isFieldPropDirty || designerHistory.busy.value"
                  @click="saveSelectedFieldProp"
                >
                  保存
                </el-button>
              </template>
            </div>
          </div>
      </div>
    </el-dialog>

    <!-- 各类弹窗 -->
    <DesignNotesDialog
      v-model="showNotesDialog"
      :form="selectedForm"
      :project-id="props.projectId"
      :revision="(fieldsDesignSnapshot || formsDesignSnapshot)?.revision"
      @saved="onNotesDialogSaved"
    />
    <el-dialog v-model="showAddForm" title="新建表单" width="360px">
      <el-form label-width="80px">
        <el-form-item v-if="editMode" label="OID"><el-input v-model="newFormCode" :maxlength="oidMaxLength(projectDbType, 'form')" @input="newFormCode = toUpperAsciiOid($event)" /></el-form-item>
        <el-form-item label="名称"><el-input v-model="newFormName" /></el-form-item>
        <el-form-item v-if="editMode" label="表单域">
          <el-input v-model="newFormDomain" placeholder="可选，自由文本（如 DM / VS）" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showAddForm = false">取消</el-button>
        <el-button type="primary" @click="addForm">确定</el-button>
      </template>
    </el-dialog>
    <el-dialog v-model="showEditForm" title="编辑表单" width="360px">
      <el-form label-width="80px">
        <el-form-item v-if="editMode" label="OID"><el-input v-model="editFormCode" :maxlength="oidMaxLength(projectDbType, 'form')" @input="editFormCode = toUpperAsciiOid($event)" /></el-form-item>
        <el-form-item label="名称"><el-input v-model="editFormName" /></el-form-item>
        <el-form-item v-if="editMode" label="表单域">
          <el-input v-model="editFormDomain" placeholder="可选，自由文本（如 DM / VS）" />
        </el-form-item>
        <el-form-item label="纸张方向">
          <el-radio-group v-model="editFormPaperOrientation" data-test="edit-form-paper-orientation">
            <el-radio label="auto">自动</el-radio>
            <el-radio label="landscape">横向</el-radio>
            <el-radio label="portrait">纵向</el-radio>
          </el-radio-group>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showEditForm = false">取消</el-button>
        <el-button type="primary" @click="updateForm">确定</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="showQuickEdit" title="快速编辑字段" width="480px" append-to-body>
      <el-form :model="quickEditProp" label-width="80px" size="small">
        <el-form-item label="字段标签">
          <el-input
            v-model="quickEditProp.label"
            :type="quickEditProp.field_type === '标签' ? 'textarea' : 'text'"
            :autosize="quickEditProp.field_type === '标签' ? { minRows: 2, maxRows: 4 } : undefined"
          />
        </el-form-item>
        <el-form-item v-if="quickEditField?.field_definition" label="字段类型">
          <el-input :model-value="quickEditField.field_definition.field_type" disabled />
        </el-form-item>
        <template v-if="quickEditField?.field_definition?.field_type === '数值'">
          <el-form-item label="整数位数">
            <el-input :model-value="quickEditField.field_definition.integer_digits" disabled />
          </el-form-item>
          <el-form-item label="小数位数">
            <el-input :model-value="quickEditField.field_definition.decimal_digits" disabled />
          </el-form-item>
        </template>
        <el-form-item
          v-if="['日期', '日期时间', '时间'].includes(quickEditField?.field_definition?.field_type)"
          label="日期格式"
        >
          <el-input :model-value="quickEditField.field_definition.date_format" disabled />
        </el-form-item>
        <el-form-item v-if="quickEditField?.field_definition?.codelist" label="字段选项">
          <el-input :model-value="quickEditField.field_definition.codelist.name" disabled />
        </el-form-item>
        <el-form-item v-if="quickEditField?.field_definition?.unit" label="单位">
          <el-input :model-value="quickEditField.field_definition.unit.symbol" disabled />
        </el-form-item>
        <el-form-item
          v-if="isDefaultValueSupported(quickEditProp.field_type, Boolean(quickEditProp.inline_mark))"
          label="默认值/覆盖"
        >
          <el-input
            v-model="quickEditProp.default_value"
            :type="quickEditProp.inline_mark ? 'textarea' : 'text'"
            :autosize="quickEditProp.inline_mark ? { minRows: 1, maxRows: 3 } : undefined"
          />
        </el-form-item>
        <el-form-item label="底纹颜色">
          <div class="color-picker">
            <button
              type="button"
              class="color-option color-option-default"
              :class="{ 'color-selected': !quickEditProp.bg_color }"
              @click="quickEditProp.bg_color = null"
            >
              默认
            </button>
            <button
              v-for="opt in BG_COLOR_OPTIONS.slice(1)"
              :key="opt.value"
              type="button"
              class="color-option"
              :class="{ 'color-selected': quickEditProp.bg_color === opt.value }"
              :style="{ background: '#' + opt.value }"
              :aria-label="`选择底纹颜色：${opt.label}`"
              :title="opt.label"
              @click="quickEditProp.bg_color = opt.value"
            ></button>
          </div>
        </el-form-item>
        <el-form-item label="文字颜色">
          <div class="color-picker">
            <button
              type="button"
              class="color-option color-option-default"
              :class="{ 'color-selected': !quickEditProp.text_color }"
              @click="quickEditProp.text_color = null"
            >
              默认
            </button>
            <button
              v-for="opt in TEXT_COLOR_OPTIONS"
              :key="opt.value"
              type="button"
              class="color-option"
              :class="{ 'color-selected': quickEditProp.text_color === opt.value }"
              :style="{ background: '#' + opt.value }"
              :aria-label="`选择文字颜色：${opt.label}`"
              :title="opt.label"
              @click="quickEditProp.text_color = opt.value"
            ></button>
          </div>
        </el-form-item>
        <el-form-item label="标签加粗">
          <el-switch v-model="quickEditProp.label_bold" :active-value="1" :inactive-value="0" />
        </el-form-item>
        <el-form-item label="标签字号">
          <el-radio-group v-model="quickEditProp.label_font_size" size="small">
            <el-radio-button label="large">大</el-radio-button>
            <el-radio-button label="default">默认</el-radio-button>
            <el-radio-button label="small">小</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item v-if="quickEditProp.field_type !== '标签' && quickEditProp.field_type !== '日志行'" label="布局">
          <el-checkbox v-model="quickEditProp.inline_mark">横向显示</el-checkbox>
        </el-form-item>
      </el-form>
      <template #footer
        ><el-button @click="showQuickEdit = false">取消</el-button
        ><el-button type="primary" @click="saveQuickEdit">确定</el-button></template
      >
    </el-dialog>

    <!-- 字典快捷增/改共享弹窗（新增 + 编辑两个实例，模式互斥；编码列恒显、占位符留空；
         normalize-draft-before-submit 恢复设计器「提交前写回规范化值」的原始失败回显，仅 add 实例需要） -->
    <CodelistQuickEditDialog
      v-model="showQuickAddCodelist"
      mode="add"
      :project-id="projectId"
      :codelists="codelists"
      add-title="新增选项"
      code-placeholder=""
      decode-placeholder=""
      :normalize-draft-before-submit="true"
      :after-change="afterCodelistDialogChange"
    />
    <CodelistQuickEditDialog
      v-model="showQuickEditCodelist"
      mode="edit"
      :codelist-id="quickEditCodelistId"
      :revision="quickEditCodelistRevision"
      :project-id="projectId"
      :codelists="codelists"
      code-placeholder=""
      decode-placeholder=""
      :after-change="afterCodelistDialogChange"
    />

    <el-dialog v-model="showQuickAddUnit" title="新增单位" width="360px" :close-on-click-modal="false">
      <el-form label-width="80px" size="small">
        <el-form-item label="符号"><el-input v-model="quickUnitSymbol" placeholder="单位符号，如 kg" /></el-form-item>
      </el-form>
      <template #footer
        ><el-button @click="showQuickAddUnit = false">取消</el-button
        ><el-button type="primary" @click="quickAddUnit">确定</el-button></template
      >
    </el-dialog>
  </div>
</template>

<style>
.designer-dialog .el-dialog__body {
  /* 底部留白：属性卡底边不再被窗口边缘裁切 */
  padding: 0 0 12px;
  height: calc(100vh - 54px);
  box-sizing: border-box;
  overflow: hidden;
}
/* 设计备注悬浮提示：popper 被 teleport 到 body，须用全局类；pre-wrap 让完整原文按换行分行 */
.fd-notes-tooltip {
  max-width: 420px;
}
.fd-notes-tooltip .fd-notes-tooltip-content {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  line-height: 1.6;
  max-height: 40vh;
  overflow-y: auto;
}
</style>

<style scoped>
.form-designer {
  display: flex;
  gap: 16px;
  height: 100%;
}
.fd-formlist {
  flex: 1 1 0;
  width: auto;
  min-width: 0;
  display: flex;
  flex-direction: column;
}
.fd-right {
  flex: 2 1 0;
  width: auto;
  min-width: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
.fd-canvas-toolbar {
  flex-wrap: nowrap;
}
.fd-canvas {
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
.fd-canvas-header {
  min-height: 24px;
  padding: 0 12px;
  margin-bottom: 12px;
  border-bottom: 1px solid var(--color-border);
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}
.fd-canvas-header-main {
  flex: 1 1 auto;
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 8px;
}
.fd-canvas-form-title {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.fd-canvas-header-count {
  margin-left: auto;
  color: var(--color-text-muted);
  font-size: 12px;
  flex-shrink: 0;
}
.fd-canvas-list {
  flex: 1;
  overflow-y: auto;
  padding: 8px;
}
.ff-item {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 4px 6px;
  border: 1px solid var(--color-border);
  margin-bottom: 2px;
  background: var(--color-bg-card);
  cursor: pointer;
}
.ff-item.ff-selected {
  border-color: var(--color-selected-border);
  background: var(--color-selected-bg);
}
.ff-drop-end {
  margin-top: 2px;
  padding: 8px 6px;
  border: 1px dashed var(--color-border);
  border-radius: 2px;
  color: var(--color-text-muted);
  font-size: 12px;
  text-align: center;
  user-select: none;
}
.ff-drop-end-active {
  border-top: 2px solid var(--color-primary);
  border-color: var(--color-primary);
  color: var(--color-primary);
}
.drag-handle {
  cursor: move;
  color: #ccc;
}
.ff-label {
  flex: 1;
  font-size: 13px;
}
.choice-codelist-row {
  display: flex;
  align-items: center;
  gap: 4px;
  width: 100%;
}
.choice-codelist-select {
  flex: 1;
  min-width: 0;
}
.choice-codelist-actions {
  display: flex;
  gap: 2px;
  flex-shrink: 0;
}
.choice-codelist-actions :deep(.el-button + .el-button) {
  margin-left: 0;
}
.choice-codelist-actions :deep(.choice-codelist-icon-btn) {
  width: 28px;
  height: 28px;
  padding: 0;
}
.color-picker {
  display: flex;
  gap: 4px;
  align-items: center;
  flex-wrap: wrap;
}
.color-option {
  width: 20px;
  height: 20px;
  border-radius: 2px;
  cursor: pointer;
  border: 1px solid #eee;
}
.color-option-default {
  width: auto;
  min-width: 36px;
  padding: 0 6px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 12px;
  color: var(--color-text-secondary);
  background: var(--color-bg-card);
  border-style: dashed;
}
.color-option.color-selected {
  border: 2px solid var(--color-primary);
}

.designer-shell {
  display: grid;
  /* 比例经 inline :style 注入 CSS 变量（可拖拽分栏，usePaneSplit 持久化） */
  grid-template-columns: var(--main-first, 0.38fr) 6px var(--main-second, 0.62fr);
  grid-template-rows: var(--left-first, 0.5fr) 6px var(--left-second, 0.5fr);
  grid-template-areas:
    'fields hresizer preview'
    'lresizer hresizer preview'
    'editor hresizer preview';
  height: 100%;
  min-height: 0;
  overflow: hidden;
  background: var(--color-bg-body);
}

.designer-fields-panel {
  grid-area: fields;
}

.designer-left-resizer {
  grid-area: lresizer;
}

.pane-h-resizer {
  grid-area: hresizer;
  position: relative;
  width: 6px;
  /* resizer 是 <button>：浏览器默认 2px outset 边框会与 ::before 分隔线叠加成双线，必须显式移除 */
  border: none;
  padding: 0;
  cursor: col-resize;
  background: transparent;
  transition: background 0.2s;
  flex-shrink: 0;
}

/* 三面板之间的单条细线：resizer 轨道中心画 1px 竖线（内缘卡片边框已移除） */
.pane-h-resizer::before {
  content: '';
  position: absolute;
  top: 0;
  bottom: 0;
  left: 50%;
  width: 1px;
  background: var(--color-border);
  transform: translateX(-50%);
}

.pane-h-resizer:hover {
  background: var(--color-primary-subtle);
}

/* 窄屏（约 1100px 以下）退化为上下堆叠：字段列表 + 属性在上，预览在下，隐藏横向拖拽条 */
@media (max-width: 1100px) {
  .designer-shell {
    grid-template-columns: 1fr;
    grid-template-rows: minmax(240px, 42vh) 6px minmax(220px, 30vh) minmax(300px, auto);
    grid-template-areas:
      'fields'
      'lresizer'
      'editor'
      'preview';
    overflow-y: auto;
  }
  .pane-h-resizer {
    display: none;
  }
  /* 堆叠时右侧/左侧成为页面外缘 → 恢复边框（preview 顶边去边框须位于基础规则之后，见文件尾媒体块）；
     整列堆叠无内缘圆角需求，清除外缘分角 */
  .designer-fields-panel,
  .designer-editor-card,
  .designer-preview-pane {
    border-radius: 0;
  }
  .designer-fields-panel {
    border-right: 1px solid var(--color-border);
  }
  .designer-editor-card {
    border-right: 1px solid var(--color-border);
  }
  .designer-preview-pane {
    border-left: 1px solid var(--color-border);
  }
}

.designer-dialog-header {
  display: flex;
  align-items: center;
  min-width: 0;
  padding-right: 32px;
  white-space: nowrap;
}

.designer-dialog-header-main {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  max-width: 100%;
}

.designer-dialog-title {
  flex: 0 1 auto;
  min-width: 0;
  /* 允许下拉框完整交互；ellipsis 留给前缀文案即可 */
  overflow: visible;
  white-space: nowrap;
  display: inline-flex;
  align-items: center;
  gap: 4px;
}

.designer-dialog-title-prefix {
  flex: 0 0 auto;
}

.designer-form-switch {
  min-width: 160px;
  max-width: min(360px, 40vw);
}

/* 去掉下拉聚焦时的强选中光标/描边提醒 */
.designer-form-switch :deep(.el-select__wrapper) {
  box-shadow: 0 0 0 1px var(--el-border-color) inset;
  cursor: pointer;
}
.designer-form-switch :deep(.el-select__wrapper.is-focused),
.designer-form-switch :deep(.el-select__wrapper.is-hovering:not(.is-focused)) {
  box-shadow: 0 0 0 1px var(--el-color-primary) inset;
}
.designer-form-switch :deep(.el-select__caret),
.designer-form-switch :deep(.el-select__suffix) {
  cursor: pointer;
}
.designer-form-switch :deep(.el-select__selected-item),
.designer-form-switch :deep(.el-select__input) {
  cursor: pointer;
  caret-color: transparent;
}

.designer-fields-panel {
  height: 100%;
  flex: 1;
  min-width: 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  transition: border-color var(--transition-fast);
  /* 三块主工作区之间只留一条细线：内缘边框移除，由 resizer ::before 的 1px 分隔线承担；
     无阴影光晕、仅外缘圆角，避免相邻面板视觉上出现第二条线 */
  border-top: 1px solid var(--color-border);
  border-left: 1px solid var(--color-border);
  border-radius: var(--radius-md) 0 0 0;
  background: var(--color-bg-card);
}

.designer-field-list {
  padding: 4px;
}

.designer-editor-card,
.designer-preview-pane,
.designer-preview-viewport {
  min-height: 0;
}

.designer-editor-card {
  grid-area: editor;
  min-width: 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
  border-left: 1px solid var(--color-border);
  border-bottom: 1px solid var(--color-border);
  border-radius: 0 0 0 var(--radius-md);
  background: var(--color-bg-card);
  overflow: hidden;
}

.pane-v-resizer {
  position: relative;
  height: 6px;
  border: none;
  padding: 0;
  cursor: row-resize;
  background: transparent;
  transition: background 0.2s;
  flex-shrink: 0;
}

/* 字段列表与属性编辑之间的单条细线：resizer 轨道中心画 1px 横线 */
.pane-v-resizer::before {
  content: '';
  position: absolute;
  left: 0;
  right: 0;
  top: 50%;
  height: 1px;
  background: var(--color-border);
  transform: translateY(-50%);
}

.pane-v-resizer:hover {
  background: var(--color-primary-subtle);
}

.designer-section-title {
  padding: 8px 12px;
  background: var(--color-bg-hover);
  border-bottom: 1px solid var(--color-border);
  font-size: 13px;
  font-weight: bold;
  display: flex;
  align-items: center;
  gap: 8px;
}

.fd-canvas-header-notes {
  /* 摘要已收敛为「只取第一行」，框宽跟随文字；min-width: 0 + ellipsis 保证空间不足时仍可收缩省略 */
  flex: 0 1 auto;
  min-width: 0;
  max-width: none;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 12px;
  font-weight: normal;
  color: var(--color-text-secondary);
  /* 独立胶囊：卡片底 + 掺主色实线边 + 阴影，暗色顶栏 primary-subtle/hover/border 几乎同色时仍一眼可见 */
  background: var(--color-bg-card);
  border: 1px solid color-mix(in srgb, var(--color-primary) 35%, var(--color-border));
  border-radius: 999px;
  box-shadow: 0 0 0 1px rgba(0, 0, 0, 0.06);
  padding: 0 10px;
  line-height: 18px;
  cursor: help;
}

.designer-empty-state {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  color: var(--color-text-muted);
}

.designer-readonly-hint {
  color: var(--color-text-muted);
  font-size: 12px;
  line-height: 1.6;
  padding: 12px;
}

.designer-editor-scroll {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 6px;
}

/* 固定底部动作栏：滚动区之外，与卡片标题同框（无分隔框线，2.9） */
.designer-editor-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 12px;
  background: var(--color-bg-card);
  flex-shrink: 0;
}

.designer-editor-actions-spacer {
  flex: 1;
}

.designer-editor-actions .el-button--primary {
  min-width: 88px;
}

/* 字段库自动完成候选条目：OID + 标签 + 类型 + 状态 */
.fd-autocomplete-item {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  line-height: 1.4;
}

.fd-autocomplete-item.is-added {
  opacity: 0.55;
}

.fd-autocomplete-oid {
  flex-shrink: 0;
  font-size: 12px;
  color: var(--color-text-muted);
  max-width: 40%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.fd-autocomplete-label {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 13px;
}

.fd-autocomplete-type {
  flex-shrink: 0;
  font-size: 11px;
  color: var(--color-text-muted);
}

.fd-autocomplete-state {
  flex-shrink: 0;
  font-size: 11px;
  color: var(--color-primary);
}

.designer-preview-pane {
  grid-area: preview;
  min-height: 0;
  display: flex;
  flex-direction: column;
  border-top: 1px solid var(--color-border);
  border-right: 1px solid var(--color-border);
  border-bottom: 1px solid var(--color-border);
  border-radius: 0 var(--radius-md) var(--radius-md) 0;
  background: var(--color-bg-card);
  overflow: hidden;
}

.designer-preview-viewport {
  flex: 1;
  min-height: 0;
  overflow: auto;
  padding: 0;
}

.designer-preview-stage {
  width: 100%;
  min-height: 100%;
}

.designer-preview-page {
  position: static;
  width: 100%;
  min-height: 100%;
  transform: none;
}

/* 窄屏堆叠：preview 顶边与 editor 底边相邻 → 去自身顶边框避免双线。
   必须位于 .designer-preview-pane 基础规则之后（同特异性下后声明者胜）。 */
@media (max-width: 1100px) {
  .designer-preview-pane {
    border-top: none;
  }
}
</style>
