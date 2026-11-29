<script setup>
import { ref, reactive, computed, watch, onMounted, nextTick, inject } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { api, genCode } from '../composables/useApi'
import { useSortableTable } from '../composables/useSortableTable'
import { useOrdinalQuickEdit } from '../composables/useOrdinalQuickEdit'
import { designSeedRevision, requireMatchingDesignSeeds, seedDesignData, useDesignWriteContext } from '../composables/designWriteSeed.js'
import { rankFuzzyMatches } from '../composables/searchRanking'
import { toUpperAsciiOid } from '../composables/oidValidation.js';
import { CircleClose, Delete, DocumentCopy, Plus, View } from '@element-plus/icons-vue'
import VisitFormPreviewDialog from './VisitFormPreviewDialog.vue'

// workspace：'list'（访视页默认）| 'flow'（访视流程标签页）；由 App.vue 顶级标签指定，实例内不切换
const props = defineProps({
  projectId: { type: Number, required: true },
  workspace: { type: String, default: 'list' },
})
const refreshKey = inject('refreshKey', ref(0))
const editMode = inject('editMode', ref(false))

const visits = ref([])
const searchVisit = ref('')
const filteredVisits = computed(() =>
  rankFuzzyMatches(visits.value, searchVisit.value, (item) => Object.values(item))
)
const matrixData = ref(null)
// 所有表单列表（用于右侧面板添加表单）
const allForms = ref([])
// 访视流程工作区：list（默认全宽列表）| flow（页面内矩阵 / 单访视）
const workspaceMode = ref(props.workspace)
const flowView = ref('matrix')
// 表单内容预览弹窗：只保留开关与被预览表单 id，预览数据由 VisitFormPreviewDialog 自持
const showFormPreview = ref(false)
const formPreviewFormId = ref(null)

// 当前选中的访视（右侧面板）
const selectedVisit = ref(null)
// 标题跟随最新显示列表；编辑种子仍独立冻结，展示刷新不授予旧卡片新的写权限。
const selectedVisitTitle = computed(() => visits.value.find((visit) => visit.id === selectedVisit.value?.id)?.name ?? selectedVisit.value?.name)
const visitEditorSeed = ref(null)
const captureContext = useDesignWriteContext(() => props.projectId)
let loadGeneration = 0
let projectionGeneration = 0
let matrixGeneration = 0
let matrixProjectionGeneration = 0
let selectionGeneration = 0
let editorGeneration = 0
let installingVisitRows = 0
const isCreatingVisit = ref(false)
const visitEditProp = reactive({ name: '', code: '' })
// 删除当前选中访视后，表格重新渲染会触发一次 current-change 自动落到其他行；
// 该标志抑制这次被动重选，避免属性卡被自动切换到其他访视。
let suppressVisitRowSelect = false

function resetVisitEditor(visit) {
  Object.assign(visitEditProp, {
    name: '',
    code: '',
  }, visit ? {
    name: visit.name || '',
    code: visit.code || '',
  } : {})
}

function clearVisitSelection() {
  editorGeneration += 1
  visitEditorSeed.value = null
  selectedVisit.value = null
  isCreatingVisit.value = false
  resetVisitEditor()
  visitsTableRef.value?.setCurrentRow(null)
}

function installVisitSelection(visit) {
  if (!visit) return clearVisitSelection()
  editorGeneration += 1
  selectedVisit.value = visit
  visitEditorSeed.value = visit
  isCreatingVisit.value = false
  resetVisitEditor(visit)
}
function selectListVisit(visit) {
  if (suppressVisitRowSelect || installingVisitRows) return
  if (visit?.id === selectedVisit.value?.id) return
  installVisitSelection(visit)
}

// 只有真实行点击才能为旧卡片显式重新播种；列表替换触发的 current-change 不授权旧输入。
function onVisitRowClick(visit) {
  suppressVisitRowSelect = false
  installVisitSelection(visit)
  visitsTableRef.value?.setCurrentRow(visit)
}

async function suppressNextVisitRowSelect() {
  suppressVisitRowSelect = true
  try {
    await reloadVisits()
    await nextTick()
    await nextTick()
  } finally {
    // reload 失败也必须释放标志，否则后续行点击/current-change 被永久吞掉
    suppressVisitRowSelect = false
  }
}

function selectFlowVisit(visit) {
  if (!installingVisitRows && visit && visit.id !== selectedVisit.value?.id) installVisitSelection(visit)
}
function onFlowVisitRowClick(visit) {
  if (visit) installVisitSelection(visit)
}

async function load() {
  const context = captureContext()
  const generation = ++loadGeneration
  const matrixReadGeneration = ++matrixGeneration
  const prefix = `/api/projects/${context.projectId}`
  const [visitRead, matrixRead, formRead] = await Promise.all([
    api.cachedGetWithMetadata(`${prefix}/visits`),
    api.cachedGetWithMetadata(`${prefix}/visit-form-matrix`),
    api.cachedGetWithMetadata(`${prefix}/forms`),
  ])
  if (!context.isCurrent() || generation !== loadGeneration) return false
  projectionGeneration += 1
  installingVisitRows += 1
  try {
    visits.value = seedDesignData(visitRead.data, visitRead.revision)
    if (matrixReadGeneration === matrixGeneration) {
      matrixData.value = seedDesignData(matrixRead.data, matrixRead.revision)
      matrixProjectionGeneration += 1
    }
    allForms.value = seedDesignData(formRead.data, formRead.revision)
    // selectedVisit/visitEditorSeed/addFormChoice 是独立旧种子，绝不由此后台读取升级。
    syncVisitForms()
    await nextTick()
  } finally {
    installingVisitRows -= 1
  }
  return context.isCurrent() && generation === loadGeneration
}
async function loadForDisplay(initialize = false) {
  const context = captureContext()
  try {
    if (await load() && initialize) nextTick(() => { if (context.isCurrent()) initVisitsSortable() })
  } catch (error) {
    if (context.isCurrent()) ElMessage.error(`访视列表刷新失败：${error.message}`)
  }
}
onMounted(() => loadForDisplay(true))
watch(() => props.projectId, () => {
  workspaceMode.value = props.workspace
  flowView.value = 'matrix'
  clearVisitSelection()
  addFormChoice.value = null
  selVisits.value = []
  cancelVisitOrdinalEdit()
  cancelVisitFormOrdinalEdit()
  showFormPreview.value = false
  formPreviewFormId.value = null
  loadForDisplay(true)
}, { flush: 'sync' })
watch(refreshKey, () => loadForDisplay())
watch(selectedVisit, syncVisitForms)
watch(() => selectedVisit.value?.id, () => { selectionGeneration += 1 }, { flush: 'sync' })

// 拖拽排序
const visitsTableRef = ref(null)
const isFiltered = computed(() => searchVisit.value.trim().length > 0)
const reorderUrl = computed(() => `/api/projects/${props.projectId}/visits/reorder`)
async function reloadVisits() {
  const context = captureContext()
  api.invalidateCache(`/api/projects/${context.projectId}`)
  const installed = await load()
  // 本地成对安装后才广播；离开的请求不触发新项目的后续读取。
  if (installed && context.isCurrent()) refreshKey.value++
  return installed
}

async function reloadAndSelectVisit(visitId, context) {
  if (!await reloadVisits() || (context && !context.isCurrent())) return
  const latest = visits.value.find((visit) => visit.id === visitId)
  if (latest) installVisitSelection(latest)
  else clearVisitSelection()
}
function captureVisitOrder() {
  const context = captureContext()
  const generation = projectionGeneration
  return { ...context, seeds: [visits.value], url: reorderUrl.value,
    isProjectionCurrent: () => context.isCurrent() && generation === projectionGeneration }
}
async function saveVisitOrder(ids, context) {
  const revision = requireMatchingDesignSeeds(...(context?.seeds || []))
  await api.postWithMetadata(context.url, ids, { revision })
  api.invalidateCache(`/api/projects/${context.projectId}`)
}
const { initSortable: initVisitsSortable, tableKey: visitsTableKey } = useSortableTable(visitsTableRef, visits, reorderUrl, {
  reloadFn: reloadVisits,
  isFiltered,
  captureContext: captureVisitOrder,
  saveOrder: saveVisitOrder,
})
function applyVisits(nextVisits) {
  visits.value = seedDesignData(nextVisits, designSeedRevision(visits.value))
}
const {
  editingId: editingVisitId,
  editingValue: editingVisitOrdinal,
  inputRef: visitOrdinalInputRef,
  startEdit: startVisitOrdinalEdit,
  commitEdit: commitVisitOrdinalEdit,
  cancelEdit: cancelVisitOrdinalEdit,
} = useOrdinalQuickEdit(visits, reorderUrl, {
  applyList: applyVisits,
  isFiltered,
  orderKey: 'sequence',
  reloadFn: reloadVisits,
  renderList: filteredVisits,
  captureContext: captureVisitOrder,
  saveOrder: saveVisitOrder,
})

// 当前访视已关联的表单列表（带 sequence）
const visitForms = ref([])
const visitFormsTableRef = ref(null)

function syncVisitForms() {
  if (!selectedVisit.value || !matrixData.value) {
    visitForms.value = []
    return
  }
  const m = matrixData.value.matrix[selectedVisit.value.id] || {}
  visitForms.value = seedDesignData(matrixData.value.forms
    .filter(f => m[f.id] != null)
    .map(f => ({ ...f, sequence: m[f.id] }))
    .sort((a, b) => a.sequence - b.sequence), designSeedRevision(matrixData.value))
}

// 当前访视未关联的表单列表（供添加用）
const availableForms = computed(() => {
  if (!selectedVisit.value || !matrixData.value) return []
  const m = matrixData.value.matrix[selectedVisit.value.id] || {}
  return allForms.value.filter(f => m[f.id] == null)
})

async function reloadVisitForms() {
  const context = captureContext()
  const generation = ++matrixGeneration
  const result = await api.getWithMetadata(`/api/projects/${context.projectId}/visit-form-matrix`)
  if (!context.isCurrent() || generation !== matrixGeneration) return false
  matrixData.value = seedDesignData(result.data, result.revision)
  matrixProjectionGeneration += 1
  syncVisitForms()
  return true
}

async function saveVisit() {
  const visitId = selectedVisit.value?.id
  const creating = isCreatingVisit.value
  if (!creating && !visitId) return
  const context = captureContext()
  const seed = visitEditorSeed.value
  const generation = editorGeneration
  const payload = { name: visitEditProp.name, code: visitEditProp.code }
  const editorCurrent = () => context.isCurrent() && generation === editorGeneration
  const unchangedEditor = { isCurrent: () => editorCurrent() && visitEditProp.name === payload.name && visitEditProp.code === payload.code }
  try {
    if (creating) {
      const created = await api.post(`/api/projects/${context.projectId}/visits`, payload)
      if (context.isCurrent()) await reloadAndSelectVisit(created.id, unchangedEditor)
      return
    }
    const revision = requireMatchingDesignSeeds(seed)
    await api.putWithMetadata(`/api/projects/${context.projectId}/visits/${visitId}`, payload, { revision })
    api.invalidateCache(`/api/projects/${context.projectId}`)
    if (context.isCurrent()) await reloadAndSelectVisit(visitId, unchangedEditor)
  } catch (e) { if (context.isCurrent()) ElMessage.error(e.message) }
}

async function del(v) {
  const context = captureContext()
  try {
    const revision = requireMatchingDesignSeeds(v)
    await ElMessageBox.confirm(`删除访视 "${v.name}"？`, '确认', { type: 'warning' })
    if (!context.isCurrent()) return
    await api.delWithMetadata(`/api/visits/${v.id}`, { revision })
    api.invalidateCache(`/api/projects/${context.projectId}`)
    if (!context.isCurrent()) return
    if (selectedVisit.value?.id === v.id) {
      suppressVisitRowSelect = true
      clearVisitSelection()
      await suppressNextVisitRowSelect()
    } else await reloadVisits()
  } catch (e) { if (context.isCurrent() && e !== 'cancel' && e !== 'close') ElMessage.error(e.message) }
}

const selVisits = ref([])
async function batchDelVisits() {
  const context = captureContext()
  const items = [...selVisits.value]
  try {
    if (!items.length) return
    const revision = requireMatchingDesignSeeds(...items)
    const delIds = new Set(items.map(v => v.id))
    await ElMessageBox.confirm(`确认删除选中的 ${items.length} 个访视？`, '批量删除', { type: 'warning' })
    if (!context.isCurrent()) return
    await api.postWithMetadata(`/api/projects/${context.projectId}/visits/batch-delete`, { ids: [...delIds] }, { revision })
    api.invalidateCache(`/api/projects/${context.projectId}`)
    if (!context.isCurrent()) return
    if (selectedVisit.value && delIds.has(selectedVisit.value.id)) {
      suppressVisitRowSelect = true
      clearVisitSelection()
      await suppressNextVisitRowSelect()
    } else await reloadVisits()
    if (context.isCurrent()) selVisits.value = []
  } catch (e) { if (context.isCurrent() && e !== 'cancel' && e !== 'close') ElMessage.error(e.message) }
}

async function copyVisit(v) {
  const context = captureContext()
  try {
    const revision = requireMatchingDesignSeeds(v)
    await api.postWithMetadata(`/api/visits/${v.id}/copy`, {}, { revision })
    api.invalidateCache(`/api/projects/${context.projectId}`)
    if (!context.isCurrent()) return
    await reloadVisits()
    if (context.isCurrent()) ElMessage.success('复制成功')
  } catch (e) { if (context.isCurrent()) ElMessage.error(e.message) }
}

function openAdd() {
  editorGeneration += 1
  visitEditorSeed.value = null
  resetVisitEditor({ code: genCode('VISIT') })
  selectedVisit.value = null
  isCreatingVisit.value = true
}

// 下拉值本身就是读取时的表单对象；不按旧 id 在新列表中重新寻找并借用新标签。
const addFormChoice = ref(null)
async function addFormToVisit() {
  const visit = selectedVisit.value
  const form = addFormChoice.value
  if (!form || !visit) return
  const context = captureContext()
  const selection = selectionGeneration
  try {
    const revision = requireMatchingDesignSeeds(visit, form)
    if (!context.isCurrent() || selection !== selectionGeneration) return
    await api.postWithMetadata(`/api/visits/${visit.id}/forms/${form.id}`, {}, { revision })
    api.invalidateCache(`/api/projects/${context.projectId}`)
    if (!context.isCurrent()) return
    if (selection === selectionGeneration && addFormChoice.value === form) addFormChoice.value = null
    await reloadVisitForms()
  } catch (e) { if (context.isCurrent()) ElMessage.error(e.message || '添加失败') }
}

// 从访视移除表单（访视流程页内移除不二次确认，2.5）
async function removeFormFromVisit(form) {
  const visit = selectedVisit.value
  if (!visit) return
  const context = captureContext()
  try {
    const revision = requireMatchingDesignSeeds(visit, form)
    await api.delWithMetadata(`/api/visits/${visit.id}/forms/${form.id}`, { revision })
    api.invalidateCache(`/api/projects/${context.projectId}`)
    if (context.isCurrent()) await reloadVisitForms()
  } catch (e) { if (context.isCurrent() && e !== 'cancel' && e !== 'close') ElMessage.error(e.message) }
}

// 打开表单预览：先备好表单 id 上下文，再打开弹窗（弹窗打开时按 id 重新解析权威数据）
function openFormPreview(form) {
  formPreviewFormId.value = form.id
  showFormPreview.value = true
}

// 更新访视中表单的 sequence
const visitFormReorderUrl = computed(() => selectedVisit.value ? `/api/visits/${selectedVisit.value.id}/forms/reorder` : '')
function captureVisitFormOrder() {
  const context = captureContext()
  const matrix = matrixProjectionGeneration
  const selection = selectionGeneration
  return { ...context, seeds: [selectedVisit.value, visitForms.value], url: visitFormReorderUrl.value,
    isProjectionCurrent: () => context.isCurrent() && matrix === matrixProjectionGeneration && selection === selectionGeneration }
}
const { initSortable: initVisitFormsSortable, tableKey: visitFormsTableKey } = useSortableTable(visitFormsTableRef, visitForms, visitFormReorderUrl, {
  reloadFn: reloadVisitForms,
  captureContext: captureVisitFormOrder,
  saveOrder: saveVisitOrder,
})
function applyVisitForms(nextVisitForms) {
  visitForms.value = seedDesignData(nextVisitForms, designSeedRevision(visitForms.value))
}
const {
  editingId: editingVisitFormId,
  editingValue: editingVisitFormOrdinal,
  inputRef: visitFormOrdinalInputRef,
  startEdit: startVisitFormOrdinalEdit,
  commitEdit: commitVisitFormOrdinalEdit,
  cancelEdit: cancelVisitFormOrdinalEdit,
} = useOrdinalQuickEdit(visitForms, visitFormReorderUrl, {
  applyList: applyVisitForms,
  orderKey: 'sequence',
  reloadFn: reloadVisitForms,
  captureContext: captureVisitFormOrder,
  saveOrder: saveVisitOrder,
})
watch([selectedVisit, visitForms, flowView, workspaceMode], () => {
  nextTick(() => initVisitFormsSortable())
})

watch(flowView, (view) => {
  if (view === 'single') {
    nextTick(() => {
      initVisitFormsSortable()
      visitsTableRef.value?.setCurrentRow(selectedVisit.value)
    })
  }
})

// 预览弹窗中切换关联（矩阵单元格点击）
async function toggleCell(visit, form) {
  const m = matrixData.value?.matrix
  if (!m) return
  const context = captureContext()
  const has = m[visit.id] && m[visit.id][form.id] != null
  try {
    const revision = requireMatchingDesignSeeds(visit, form)
    if (has) await api.delWithMetadata(`/api/visits/${visit.id}/forms/${form.id}`, { revision })
    else await api.postWithMetadata(`/api/visits/${visit.id}/forms/${form.id}`, {}, { revision })
    api.invalidateCache(`/api/projects/${context.projectId}`)
    if (context.isCurrent()) await reloadVisitForms()
  } catch (e) { if (context.isCurrent() && e !== 'cancel' && e !== 'close') ElMessage.error(e.message || '操作失败') }
}
</script>

<template>
  <div style="display:flex;flex-direction:column;height:calc(100vh - 160px)">
    <template v-if="workspaceMode === 'list'">
      <div style="display:flex;gap:12px;align-items:stretch;flex:1;min-height:0">
        <div style="flex:1;min-width:0;display:flex;flex-direction:column">
          <!-- 访视列表工具栏（「访视流程」为顶级标签页，不再在页内提供入口） -->
          <div class="list-toolbar">
            <el-tooltip content="新增访视" placement="top">
              <el-button type="primary" size="small" :icon="Plus" aria-label="新增访视" @click="openAdd" />
            </el-tooltip>
            <el-tooltip content="批量删除访视" placement="top">
              <el-button type="danger" size="small" :icon="Delete" aria-label="批量删除访视" :disabled="!selVisits.length" @click="batchDelVisits" />
            </el-tooltip>
            <el-input
              v-model="searchVisit"
              placeholder="搜索访视..."
              clearable
              size="small"
              style="width:180px"
            />
          </div>
          <el-table :key="visitsTableKey" ref="visitsTableRef" :data="filteredVisits" size="small" border highlight-current-row row-key="id"
            :row-style="{ cursor: 'pointer' }"
            @row-click="onVisitRowClick"
            @current-change="selectListVisit"
            @selection-change="r => selVisits = r" style="width:100%" height="100%">
            <el-table-column width="32" v-if="!isFiltered">
              <template #default><span class="drag-handle" style="cursor:move;color:var(--color-text-muted)">☰</span></template>
            </el-table-column>
            <el-table-column type="selection" width="40" />
            <el-table-column label="序号" width="100">
              <template #default="{ row }">
                <el-input-number
                  v-if="workspaceMode === 'list' && editingVisitId === row.id"
                  ref="visitOrdinalInputRef"
                  v-model="editingVisitOrdinal"
                  :min="1"
                  :max="filteredVisits.length"
                  :controls="false"
                  size="small"
                  style="width:80px"
                  @click.stop
                  @keyup.enter.stop="commitVisitOrdinalEdit"
                  @keydown.esc.stop.prevent="cancelVisitOrdinalEdit"
                  @blur="cancelVisitOrdinalEdit"
                />
                <button
                  v-else-if="workspaceMode === 'list'"
                  type="button"
                  style="border:none;background:transparent;padding:0;cursor:pointer"
                  @click.stop
                  @dblclick.stop="startVisitOrdinalEdit(row)"
                >
                  <span class="ordinal-cell">{{ row.sequence }}</span>
                </button>
              </template>
            </el-table-column>
            <el-table-column v-if="editMode" prop="code" label="OID" min-width="110" show-overflow-tooltip />
            <el-table-column prop="name" label="访视名称" show-overflow-tooltip />
            <el-table-column label="操作" width="90" fixed="right">
              <template #default="{ row }">
                <el-tooltip content="复制" placement="top">
                  <el-button size="small" link :icon="DocumentCopy" aria-label="复制" @click.stop="copyVisit(row)" />
                </el-tooltip>
                <el-tooltip content="删除" placement="top">
                  <el-button type="danger" size="small" link :icon="Delete" aria-label="删除" @click.stop="del(row)" />
                </el-tooltip>
              </template>
            </el-table-column>
          </el-table>
        </div>

        <div style="width:320px;display:flex;flex-direction:column;flex-shrink:0">
          <div class="pane-tool-slot">
            <b>{{ isCreatingVisit ? '新增访视' : (selectedVisit ? '编辑访视' : '属性编辑') }}</b>
          </div>
          <div style="flex:1;min-height:0;border:1px solid var(--color-border);border-radius:4px;display:flex;flex-direction:column;overflow:hidden">
            <div v-if="!selectedVisit && !isCreatingVisit" style="flex:1;display:flex;align-items:center;justify-content:center;color:var(--color-text-muted);font-size:12px">← 点击行或新增访视</div>
            <div v-else style="flex:1;overflow-y:auto;padding:8px">
              <el-form :model="visitEditProp" label-width="70px" size="small">
                <el-form-item v-if="editMode" label="OID">
                  <el-input v-model="visitEditProp.code" @input="visitEditProp.code = toUpperAsciiOid($event)" />
                </el-form-item>
                <el-form-item label="访视名称"><el-input v-model="visitEditProp.name" /></el-form-item>
              </el-form>
              <div style="display:flex;gap:8px;margin-top:4px">
                <el-button size="small" style="flex:1" @click="clearVisitSelection">取消</el-button>
                <el-button type="primary" size="small" style="flex:1" @click="saveVisit">保存</el-button>
              </div>
            </div>
          </div>
        </div>
      </div>
    </template>

    <template v-else>
      <!-- 访视流程工作区 -->
      <div class="pane-tool-slot visit-flow-header">
        <b>访视流程</b>
        <span v-if="flowView === 'matrix'" style="color:var(--color-text-muted);font-size:12px">点击单元格可切换关联，数字为表单在该访视中的序号</span>
        <div style="margin-left:auto" />
        <el-switch
          v-model="flowView"
          size="small"
          inline-prompt
          inactive-text="矩阵"
          active-text="列表"
          :active-value="'single'"
          :inactive-value="'matrix'"
        />
      </div>

      <div v-if="flowView === 'matrix'" style="flex:1;min-height:0;overflow:auto">
        <template v-if="matrixData && matrixData.forms.length && matrixData.visits.length">
          <table class="matrix-table">
            <thead>
              <tr>
                <th style="min-width:40px">#</th>
                <th>表单 \ 访视</th>
                <th v-for="v in matrixData.visits" :key="v.id">{{ v.name }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(f, fIndex) in matrixData.forms" :key="f.id">
                <td style="text-align:center;color:var(--color-text-muted);font-size:11px">{{ fIndex + 1 }}</td>
                <td>{{ f.name }}</td>
                <td v-for="v in matrixData.visits" :key="v.id"
                  class="matrix-cell"
                  :class="{ checked: matrixData.matrix[v.id] && matrixData.matrix[v.id][f.id] != null }"
                  @click="toggleCell(v, f)">
                  {{ matrixData.matrix[v.id] && matrixData.matrix[v.id][f.id] != null ? matrixData.matrix[v.id][f.id] : '' }}
                </td>
              </tr>
            </tbody>
          </table>
        </template>
        <div v-else style="color:var(--color-text-muted);text-align:center;padding:40px">
          暂无数据，请先添加访视和表单
        </div>
      </div>

      <div v-if="flowView === 'single'" style="flex:1;min-height:0;display:flex;gap:16px">
        <!-- 单访视：左列表只读选择 -->
        <div style="width:50%;min-width:0;display:flex;flex-direction:column">
          <el-table :key="visitsTableKey" ref="visitsTableRef" :data="filteredVisits" size="small" border highlight-current-row row-key="id"
            @current-change="selectFlowVisit" @row-click="onFlowVisitRowClick" style="width:100%" height="100%">
            <el-table-column label="序号" width="100">
              <template #default="{ row }"><span class="ordinal-cell">{{ row.sequence }}</span></template>
            </el-table-column>
            <el-table-column v-if="editMode" prop="code" label="OID" min-width="110" show-overflow-tooltip />
            <el-table-column prop="name" label="访视名称" show-overflow-tooltip />
          </el-table>
        </div>
        <!-- 单访视：右侧表单关系维护 -->
        <div v-if="selectedVisit" style="width:50%;min-width:0;display:flex;flex-direction:column">
          <div class="pane-tool-slot">
            <b>{{ selectedVisitTitle }}</b>
            <span style="color:var(--color-text-muted);font-size:12px">关联表单 {{ visitForms.length }} 个</span>
          </div>
          <div class="list-toolbar">
            <el-select v-model="addFormChoice" value-key="id" filterable clearable placeholder="选择要添加的表单" size="small" style="flex:1">
              <el-option v-for="f in availableForms" :key="f.id" :label="f.name + ' (' + f.code + ')'" :value="f" />
            </el-select>
            <el-button type="primary" size="small" :disabled="!addFormChoice" @click="addFormToVisit">添加</el-button>
          </div>
          <div style="flex:1;min-height:0">
            <el-table
              :key="visitFormsTableKey"
              ref="visitFormsTableRef"
              :data="visitForms"
              size="small"
              border
              highlight-current-row
              row-key="id"
              style="width:100%"
              height="100%"
            >
              <el-table-column width="32">
                <template #default><span class="drag-handle" style="cursor:move;color:var(--color-text-muted)">☰</span></template>
              </el-table-column>
              <el-table-column label="序号" width="100">
                <template #default="{ row }">
                  <el-input-number
                    v-if="editingVisitFormId === row.id"
                    ref="visitFormOrdinalInputRef"
                    v-model="editingVisitFormOrdinal"
                    :min="1"
                    :max="visitForms.length"
                    :controls="false"
                    size="small"
                    style="width:80px"
                    @click.stop
                    @keyup.enter.stop="commitVisitFormOrdinalEdit"
                    @keydown.esc.stop.prevent="cancelVisitFormOrdinalEdit"
                    @blur="cancelVisitFormOrdinalEdit"
                  />
                  <button
                    v-else
                    type="button"
                    style="border:none;background:transparent;padding:0;cursor:pointer"
                    @click.stop
                    @dblclick.stop="startVisitFormOrdinalEdit(row)"
                  >
                    <span class="ordinal-cell">{{ row.sequence }}</span>
                  </button>
                </template>
              </el-table-column>
              <el-table-column prop="name" label="表单名称" show-overflow-tooltip />
              <el-table-column label="操作" width="90" fixed="right">
                <template #default="{ row }">
                  <el-tooltip content="预览" placement="top">
                    <el-button type="primary" size="small" link :icon="View" aria-label="预览" @click.stop="openFormPreview(row)" />
                  </el-tooltip>
                  <el-tooltip content="移除" placement="top">
                    <el-button type="danger" size="small" link :icon="CircleClose" aria-label="移除" @click.stop="removeFormFromVisit(row)" />
                  </el-tooltip>
                </template>
              </el-table-column>
              <template #empty>
                <div style="color:var(--color-text-muted);font-size:13px;padding:20px;text-align:center">
                  暂无关联表单，请在上方选择后点击添加
                </div>
              </template>
            </el-table>
          </div>
        </div>
        <div v-else style="width:50%;min-width:0;display:flex;align-items:center;justify-content:center;color:var(--color-text-muted);font-size:14px;border:1px dashed var(--color-border);border-radius:4px">
          ← 点击左侧访视行查看和编辑关联表单
        </div>
      </div>
    </template>
  </div>
  <VisitFormPreviewDialog v-model="showFormPreview" :project-id="projectId" :form-id="formPreviewFormId" />
</template>
