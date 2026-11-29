<script setup>
import { ref, reactive, computed, watch, onScopeDispose, nextTick, inject } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { api, genCode, truncRefs, getApiSessionGeneration } from '../composables/useApi'
import { buildPartialDeleteMessage, confirmReferenceAwareBatchDelete, formatFieldReference, showReferenceBlockedAlert } from '../composables/referenceDeleteGuard'
import { useSortableTable } from '../composables/useSortableTable'
import { useOrdinalQuickEdit } from '../composables/useOrdinalQuickEdit'
import { designSeedRevision, requireMatchingDesignSeeds, seedDesignData, useDesignWriteContext } from '../composables/designWriteSeed.js'
import { rankFuzzyMatches } from '../composables/searchRanking'
import { OID_ERROR, isValidOptionalOid, toUpperAsciiOid } from '../composables/oidValidation.js'
import { Delete, DocumentCopy, EditPen, Plus } from '@element-plus/icons-vue'

const props = defineProps({
  projectId: { type: Number, required: true },
  // 宿主可见性（App 懒加载宿主转发 activeTab === 'codelists'）：仅可见时执行读取；
  // 隐藏期间推迟，重新可见时本地重读一次。默认 true 保持独立挂载的原行为。
  active: { type: Boolean, default: true },
  // 宿主上下文计数（App 对项目/页签每次变化逐次递增，单调转发）：prop 层会把同一调度
  // 批次内 A→B→A / 隐藏→显示的中间态坍缩成最终值，子组件无法自行察觉；计数前进即视为
  // 一次上下文迁移，先同步失效在途读取再合并一次新鲜读取。独立挂载（默认 0）不依赖它。
  contextVersion: { type: Number, default: 0 },
})
const refreshKey = inject('refreshKey', ref(0))
const editMode = inject('editMode', ref(false))

const codelists = ref([])
// 左侧：字典搜索
const searchCl = ref('')
const filteredCodelists = computed(() =>
  rankFuzzyMatches(codelists.value, searchCl.value, (item) => Object.values(item))
)

// 右侧：选项搜索（搜索时禁用拖拽，保留原始数据顺序）
const searchOpt = ref('')
const selected = ref(null)
const captureContext = useDesignWriteContext(() => props.projectId)
let projectionGeneration = 0
let selectionGeneration = 0
function captureManagementContext() {
  const ticket = readTicket
  const version = props.contextVersion
  return captureContext(() => props.active && ticket === readTicket && version === props.contextVersion)
}
function optionSearchTexts(option) {
  return [option.code, option.decode, `${option.code ?? ''}${option.decode ?? ''}`]
}
const visibleOptions = computed(() =>
  rankFuzzyMatches(selected.value?.options || [], searchOpt.value, optionSearchTexts)
)
const showAddCl = ref(false)
const showAddOpt = ref(false)
const clForm = reactive({ name: '', code: '', description: '' })
const optForm = reactive({ code: '', decode: '' })

const codelistsTableRef = ref(null)
const optionsTableRef = ref(null)
const isCodelistsFiltered = computed(() => searchCl.value.trim().length > 0)
const isOptionsFiltered = computed(() => searchOpt.value.trim().length > 0)
const codelistsReorderUrl = computed(() => `/api/projects/${props.projectId}/codelists/reorder`)
const optionsReorderUrl = computed(() => selected.value ? `/api/projects/${props.projectId}/codelists/${selected.value.id}/options/reorder` : '')

// 读生命周期守卫：readTicket 在项目/可见性变化时先于任何 await 递增（卸载同样递增），
// readGeneration 每次进入 load 递增。迟到的隐藏/被取代/跨项目/跨会话/卸载读取一律不发布、
// 不反馈，防止项目 A→B→A 或隐藏→显示复活已离开的读取。写操作路径（reload/排序等）仍走
// 默认参数：失败照原语义向上抛出由调用方提示；仅触发器路径用 reportReadFailure 本地报告。
let readTicket = 0
let readGeneration = 0
let disposed = false
onScopeDispose(() => {
  disposed = true
  readTicket += 1
})

async function load({ reportReadFailure = false } = {}) {
  const pid = props.projectId
  const ticket = readTicket
  const authSession = getApiSessionGeneration()
  const generation = ++readGeneration
  const readCurrent = () =>
    !disposed &&
    ticket === readTicket &&
    pid === props.projectId &&
    generation === readGeneration &&
    getApiSessionGeneration() === authSession
  try {
    const loaded = await api.cachedGetWithMetadata(`/api/projects/${pid}/codelists`)
    if (!readCurrent()) return false
    projectionGeneration += 1
    codelists.value = seedDesignData(loaded.data, loaded.revision)
    if (selected.value) {
      selected.value = codelists.value.find(item => item.id === selected.value.id) || null
    }
    nextTick(() => {
      if (!readCurrent()) return
      initCodelistsSortable()
      initOptionsSortable()
    })
    return true
  } catch (e) {
    if (!readCurrent()) return false
    if (reportReadFailure) {
      ElMessage.error(`字典列表刷新失败：${e.message}`)
      return false
    }
    throw e
  }
}
// 写操作后强制刷新：先失效缓存，再重新加载，最后 bump 全局 refreshKey 让其他 Tab 同步字典名/选项
async function reload() {
  const context = captureManagementContext()
  api.invalidateCache(`/api/projects/${context.projectId}/codelists`)
  const installed = await load()
  if (installed && context.isCurrent()) refreshKey.value++
}
function captureCodelistOrder() {
  const context = captureManagementContext()
  const generation = projectionGeneration
  return { ...context, seeds: [codelists.value], url: codelistsReorderUrl.value,
    isProjectionCurrent: () => context.isCurrent() && generation === projectionGeneration }
}
function captureOptionOrder() {
  const context = captureManagementContext()
  const generation = projectionGeneration
  const selection = selectionGeneration
  return { ...context, seeds: [selected.value], url: optionsReorderUrl.value,
    isProjectionCurrent: () => context.isCurrent() && generation === projectionGeneration && selection === selectionGeneration }
}
async function saveManagementOrder(ids, context) {
  const revision = requireMatchingDesignSeeds(...(context?.seeds || []))
  await api.postWithMetadata(context.url, ids, { revision })
  api.invalidateCache(`/api/projects/${context.projectId}/codelists`)
}
const { initSortable: initCodelistsSortable, tableKey: codelistsTableKey } = useSortableTable(
  codelistsTableRef,
  filteredCodelists,
  codelistsReorderUrl,
  { reloadFn: reload, isFiltered: isCodelistsFiltered, captureContext: captureCodelistOrder, saveOrder: saveManagementOrder }
)
const optionSourceList = computed(() => selected.value?.options || [])
async function reloadSelectedOptions() {
  const id = selected.value?.id
  const context = captureManagementContext()
  const generation = selectionGeneration
  await reload()
  if (context.isCurrent() && generation === selectionGeneration && id) selected.value = codelists.value.find(c => c.id === id) || null
}
const { initSortable: initOptionsSortable, tableKey: optionsTableKey } = useSortableTable(
  optionsTableRef,
  optionSourceList,
  optionsReorderUrl,
  { reloadFn: reloadSelectedOptions, isFiltered: isOptionsFiltered, renderList: visibleOptions,
    captureContext: captureOptionOrder, saveOrder: saveManagementOrder }
)
function applyCodelists(nextCodelists) {
  const selectedId = selected.value?.id ?? null
  codelists.value = seedDesignData(nextCodelists, designSeedRevision(codelists.value))
  if (selectedId != null) {
    selected.value = codelists.value.find((item) => item.id === selectedId) || null
  }
}
function applyOptions(nextOptions) {
  if (!selected.value) return
  const selectedId = selected.value.id
  const nextCodelists = codelists.value.map((item) => (
    item.id === selectedId ? { ...item, options: nextOptions } : item
  ))
  codelists.value = seedDesignData(nextCodelists, designSeedRevision(codelists.value))
  selected.value = codelists.value.find((item) => item.id === selectedId) || null
}
const {
  editingId: editingCodelistId,
  editingValue: editingCodelistOrdinal,
  inputRef: codelistOrdinalInputRef,
  startEdit: startCodelistOrdinalEdit,
  commitEdit: commitCodelistOrdinalEdit,
  cancelEdit: cancelCodelistOrdinalEdit,
} = useOrdinalQuickEdit(codelists, codelistsReorderUrl, {
  applyList: applyCodelists,
  isFiltered: isCodelistsFiltered,
  reloadFn: reload,
  renderList: filteredCodelists,
  captureContext: captureCodelistOrder,
  saveOrder: saveManagementOrder,
})
const {
  editingId: editingOptionId,
  editingValue: editingOptionOrdinal,
  inputRef: optionOrdinalInputRef,
  startEdit: startOptionOrdinalEdit,
  commitEdit: commitOptionOrdinalEdit,
  cancelEdit: cancelOptionOrdinalEdit,
} = useOrdinalQuickEdit(optionSourceList, optionsReorderUrl, {
  applyList: applyOptions,
  isFiltered: isOptionsFiltered,
  reloadFn: reloadSelectedOptions,
  renderList: visibleOptions,
  captureContext: captureOptionOrder,
  saveOrder: saveManagementOrder,
})
// 读取触发结构（单一批量 watcher）：
// 项目 id / 可见性 / 宿主上下文计数 / 注入 refreshKey 四个源合并进一个 immediate 批量
// watcher，满足迁移时直接触发读取。Vue 的批量调度已合并同一批次内的多次变化，不另设
// nextTick 读队列——unowned 队列回调不受组件 effect scope 约束，卸载后仍会发出迟到的
// GET（F2：排起的激活读在卸载后发请求）。
// - contextVersion 前进（宿主对项目/页签每次变化逐次计数，prop 层坍缩掉同批次中间态）：
//   视为一次上下文迁移，先递增 readTicket 使在途读取失效；
// - 项目/可见性的净变化（独立挂载或真实顺序变化）同样失效在途读取；
// - 可见时的迁移失效本项目字典缓存并立即重读；隐藏的消费者推迟（不排队）；
// - refreshKey（全局刷新广播 / 写后广播）仅触发可见重读，不推进迁移票据；
// - 项目净变化时清空选中/选项（同批次 A→B→A 的最终值等于初始值，不重置选中）。
let readTriggerPrimed = false
let lastSeenContextVersion = 0
watch(
  [() => props.projectId, () => props.active, () => props.contextVersion, refreshKey],
  ([pid, active, version], [prevPid, prevActive, prevVersion, prevRefreshKey]) => {
    if (!readTriggerPrimed) {
      readTriggerPrimed = true
      lastSeenContextVersion = version
      if (active) load({ reportReadFailure: true })
      return
    }
    let transitioned = false
    if (version !== prevVersion || version !== lastSeenContextVersion) {
      // 宿主计数前进：含坍缩批次在内的上下文迁移，先失效在途读取
      readTicket += 1
      lastSeenContextVersion = version
      transitioned = true
    }
    if (pid !== prevPid || active !== prevActive) {
      // 净变化（独立挂载或真实顺序变化）同样失效在途读取
      readTicket += 1
      transitioned = true
    }
    const refreshRequested = refreshKey.value !== prevRefreshKey
    if (!props.active) return
    if (transitioned) api.invalidateCache(`/api/projects/${props.projectId}/codelists`)
    if (transitioned || refreshRequested) load({ reportReadFailure: true })
  },
  { immediate: true },
)
watch(() => props.projectId, () => { selected.value = null; selOpts.value = []; selCls.value = []; cancelCodelistOrdinalEdit(); cancelOptionOrdinalEdit() }, { flush: 'sync' })
watch(() => selected.value?.id, () => { selectionGeneration += 1; selOpts.value = []; cancelOptionOrdinalEdit(); nextTick(() => initOptionsSortable()) }, { flush: 'sync' })

// 字典名称列宽持久化
const codelistNameColWidth = ref(parseInt(localStorage.getItem('crf_codelistNameColWidth')) || 120)
function onClTableHeaderDragend(newWidth, _, col) {
  if (col.property === 'name') localStorage.setItem('crf_codelistNameColWidth', Math.round(newWidth))
}

async function addCl() {
  if (!isValidOptionalOid(clForm.code)) return ElMessage.warning(OID_ERROR)
  try {
    await api.post(`/api/projects/${props.projectId}/codelists`, { ...clForm })
    showAddCl.value = false; clForm.name = ''; clForm.code = ''; clForm.description = ''; reload()
  } catch (e) { ElMessage.error(e.message) }
}

async function copyCl(c) {
  const context = captureManagementContext()
  try {
    const revision = requireMatchingDesignSeeds(c)
    await api.postWithMetadata(`/api/projects/${context.projectId}/codelists/${c.id}/copy`, {}, { revision })
    api.invalidateCache(`/api/projects/${context.projectId}/codelists`)
    if (!context.isCurrent()) return
    await reload()
    if (context.isCurrent()) ElMessage.success('复制成功')
  } catch (e) { if (context.isCurrent()) ElMessage.error(e.message) }
}

async function delCl(c) {
  const context = captureManagementContext()
  try {
    const revision = requireMatchingDesignSeeds(c)
    const refs = await api.get(`/api/projects/${context.projectId}/codelists/${c.id}/references?include_unplaced=true`)
    if (!context.isCurrent()) return
    if (refs.length) {
      const msg = truncRefs(refs.map(formatFieldReference))
      return await showReferenceBlockedAlert(ElMessageBox, `该字典被以下字段引用，需先解除相关字段的引用：\n${msg}`)
    }
    await ElMessageBox.confirm(`确认删除字典 "${c.name}"？`, '删除确认', { type: 'warning' })
    if (!context.isCurrent()) return
    await api.delWithMetadata(`/api/projects/${context.projectId}/codelists/${c.id}`, { revision })
    api.invalidateCache(`/api/projects/${context.projectId}/codelists`)
    if (!context.isCurrent()) return
    if (selected.value?.id === c.id) selected.value = null
    await reload()
  } catch (e) { if (context.isCurrent() && e !== 'cancel' && e !== 'close') ElMessage.error(e.message) }
}

const selCls = ref([])
async function batchDelCl() {
  const context = captureManagementContext()
  try {
    const items = [...selCls.value]
    const ids = items.map(c => c.id)
    if (!ids.length) return ElMessage.warning('请先选择要删除的字典')
    const revision = requireMatchingDesignSeeds(...items)
    const refsMap = await api.post(`/api/projects/${context.projectId}/codelists/batch-references?include_unplaced=true`, { ids })
    if (!context.isCurrent()) return
    const toDelete = await confirmReferenceAwareBatchDelete(ElMessageBox, {
      items,
      refsMap,
      noun: '字典',
      nameOf: (c) => c.name,
      describeRefs: (refs) => truncRefs(refs.map(formatFieldReference), 3, '、'),
    })
    if (!context.isCurrent() || !toDelete.length) return
    const deleteIds = toDelete.map((x) => x.id)
    const { deleted } = (await api.postWithMetadata(`/api/projects/${context.projectId}/codelists/batch-delete`, { ids: deleteIds }, { revision })).data
    api.invalidateCache(`/api/projects/${context.projectId}/codelists`)
    if (!context.isCurrent()) return
    selCls.value = []
    if (deleteIds.includes(selected.value?.id)) selected.value = null
    await reload()
    if (context.isCurrent() && toDelete.length < items.length) ElMessage.success(buildPartialDeleteMessage('字典', deleted, items.length - toDelete.length))
  } catch (e) { if (context.isCurrent() && e !== 'cancel' && e !== 'close') ElMessage.error(e.message) }
}

const selOpts = ref([])
const optionsRowClassName = ({ row }) => (selOpts.value.some((o) => o.id === row.id) ? 'is-selected-row' : '')
async function batchDelOpt() {
  const selection = selectionGeneration
  const context = captureManagementContext()
  const target = selected.value
  const items = [...selOpts.value]
  const current = () => context.isCurrent() && selection === selectionGeneration
  try {
    if (!items.length) return ElMessage.warning('请先选择要删除的选项')
    const revision = requireMatchingDesignSeeds(target, ...items)
    await ElMessageBox.confirm(`确认删除选中的 ${items.length} 个选项？`, '批量删除', { type: 'warning' })
    if (!current()) return
    await api.postWithMetadata(`/api/projects/${context.projectId}/codelists/${target.id}/options/batch-delete`, { ids: items.map(o => o.id) }, { revision })
    api.invalidateCache(`/api/projects/${context.projectId}/codelists`)
    if (!context.isCurrent()) return
    if (current()) selOpts.value = []
    await reloadSelectedOptions()
  } catch (e) { if (current() && e !== 'cancel' && e !== 'close') ElMessage.error(e.message) }
}

let addOptionSeed = null
let addOptionContext = null
function openAddOpt() {
  const n = selected.value?.options?.length || 0
  addOptionSeed = selected.value
  addOptionContext = captureManagementContext()
  optForm.code = `C.${n + 1}`; optForm.decode = ''
  showAddOpt.value = true
}

async function addOpt() {
  if (!optForm.code.trim()) return ElMessage.warning('请输入编码值')
  if (!optForm.decode.trim()) return ElMessage.warning('请输入标签')
  const context = addOptionContext
  const target = addOptionSeed
  const payload = { ...optForm }
  const current = () => context?.isCurrent() && addOptionContext === context && showAddOpt.value
  try {
    const revision = requireMatchingDesignSeeds(target)
    if (!current()) return
    await api.postWithMetadata(`/api/projects/${context.projectId}/codelists/${target.id}/options`, payload, { revision })
    api.invalidateCache(`/api/projects/${context.projectId}/codelists`)
    if (!context.isCurrent()) return
    if (current() && optForm.code === payload.code && optForm.decode === payload.decode) {
      showAddOpt.value = false; optForm.code = ''; optForm.decode = ''
    }
    await reloadSelectedOptions()
  } catch (e) { if (current()) ElMessage.error(e.message) }
}

async function delOpt(o) {
  const context = captureManagementContext()
  const target = selected.value
  const selection = selectionGeneration
  const current = () => context.isCurrent() && selection === selectionGeneration
  try {
    const revision = requireMatchingDesignSeeds(target, o)
    await ElMessageBox.confirm(`确认删除选项 "${o.decode || o.code}"？`, '删除确认', { type: 'warning' })
    if (!current()) return
    await api.delWithMetadata(`/api/projects/${context.projectId}/codelists/${target.id}/options/${o.id}`, { revision })
    api.invalidateCache(`/api/projects/${context.projectId}/codelists`)
    if (context.isCurrent()) await reloadSelectedOptions()
  } catch (e) { if (current() && e !== 'cancel' && e !== 'close') ElMessage.error(e.message) }
}

const showEditCl = ref(false)
const editClForm = reactive({ name: '', code: '', description: '' })
const editClTarget = ref(null)
let editClContext = null

function openEditCl(c) {
  Object.assign(editClForm, { name: c.name, code: c.code || '', description: c.description || '' })
  editClContext = captureManagementContext()
  editClTarget.value = c; showEditCl.value = true
}

async function updateCl() {
  if (!isValidOptionalOid(editClForm.code)) return ElMessage.warning(OID_ERROR)
  const context = editClContext
  const target = editClTarget.value
  const payload = { ...editClForm }
  const current = () => context?.isCurrent() && editClContext === context && showEditCl.value
  try {
    const revision = requireMatchingDesignSeeds(target)
    if (!current()) return
    const refs = await api.get(`/api/projects/${context.projectId}/codelists/${target.id}/references`)
    if (!current()) return
    if (refs.length) {
      const msg = truncRefs(refs.map(r => `${r.form_name}(${r.form_code})-${r.field_label}(${r.field_var})`))
      await ElMessageBox.confirm(`修改将影响以下字段：\n${msg}\n确认修改？`, '影响提醒', { type: 'warning' })
    }
    if (!current()) return
    await api.putWithMetadata(`/api/projects/${context.projectId}/codelists/${target.id}`, payload, { revision })
    api.invalidateCache(`/api/projects/${context.projectId}/codelists`)
    if (!context.isCurrent()) return
    await reload()
    if (current() && Object.keys(payload).every(key => editClForm[key] === payload[key])) showEditCl.value = false
  } catch (e) { if (current() && e !== 'cancel' && e !== 'close') ElMessage.error(e.message) }
}

const showEditOpt = ref(false)
const editOptForm = reactive({ code: '', decode: '' })
const editOptTarget = ref(null)
let editOptDictionary = null
let editOptContext = null

function openEditOpt(o) {
  Object.assign(editOptForm, { code: o.code || '', decode: o.decode || '' })
  editOptDictionary = selected.value
  editOptContext = captureManagementContext()
  editOptTarget.value = o; showEditOpt.value = true
}

async function updateOpt() {
  if (!editOptForm.code.trim()) return ElMessage.warning('请输入编码值')
  if (!editOptForm.decode.trim()) return ElMessage.warning('请输入标签')
  const context = editOptContext
  const target = editOptTarget.value
  const dictionary = editOptDictionary
  const payload = { ...editOptForm }
  const current = () => context?.isCurrent() && editOptContext === context && showEditOpt.value
  try {
    const revision = requireMatchingDesignSeeds(dictionary, target)
    if (!current()) return
    const refs = await api.get(`/api/projects/${context.projectId}/codelists/${dictionary.id}/references`)
    if (!current()) return
    if (refs.length) {
      const msg = truncRefs(refs.map(r => `${r.form_name}(${r.form_code})-${r.field_label}(${r.field_var})`))
      await ElMessageBox.confirm(`修改将影响以下字段：\n${msg}\n确认修改？`, '影响提醒', { type: 'warning' })
    }
    if (!current()) return
    await api.putWithMetadata(`/api/projects/${context.projectId}/codelists/${dictionary.id}/options/${target.id}`, payload, { revision })
    api.invalidateCache(`/api/projects/${context.projectId}/codelists`)
    if (!context.isCurrent()) return
    await reload()
    if (current() && editOptForm.code === payload.code && editOptForm.decode === payload.decode) showEditOpt.value = false
  } catch (e) { if (current() && e !== 'cancel' && e !== 'close') ElMessage.error(e.message) }
}

function openAddCl() {
  clForm.code = genCode('CL')
  showAddCl.value = true
}

</script>

<template>
  <div style="display:flex;gap:16px;height:calc(100vh - 160px)">
    <!-- 左侧：字典列表 -->
    <div style="width:50%;min-width:0;display:flex;flex-direction:column">
      <div class="list-toolbar">
        <el-tooltip content="新增字典" placement="top">
          <el-button type="primary" size="small" :icon="Plus" aria-label="新增字典" @click="openAddCl" />
        </el-tooltip>
        <el-tooltip content="批量删除字典" placement="top">
          <el-button type="danger" size="small" :icon="Delete" aria-label="批量删除字典" :disabled="!selCls.length" @click="batchDelCl" />
        </el-tooltip>
        <el-input
          v-model="searchCl"
          placeholder="搜索选项..."
          clearable
          size="small"
          style="width:180px"
        />
      </div>
      <el-table :key="codelistsTableKey" ref="codelistsTableRef" :data="filteredCodelists" size="small" border highlight-current-row
        @current-change="r => selected = r" @header-dragend="onClTableHeaderDragend"
        @selection-change="r => selCls = r" style="width:100%" height="100%" row-key="id">
        <el-table-column width="32" v-if="!isCodelistsFiltered">
          <template #default><span class="drag-handle" style="cursor:move;color:var(--color-text-muted)" role="button" aria-label="拖拽排序" tabindex="0">☰</span></template>
        </el-table-column>
        <el-table-column type="selection" width="40" />
        <el-table-column label="序号" width="100">
          <template #default="{ row, $index }">
            <el-input-number
              v-if="editingCodelistId === row.id"
              ref="codelistOrdinalInputRef"
              v-model="editingCodelistOrdinal"
              :min="1"
              :max="filteredCodelists.length"
              :controls="false"
              size="small"
              style="width:80px"
              @click.stop
              @keyup.enter.stop="commitCodelistOrdinalEdit"
              @keydown.esc.stop.prevent="cancelCodelistOrdinalEdit"
              @blur="cancelCodelistOrdinalEdit"
            />
            <button
              v-else
              type="button"
              style="border:none;background:transparent;padding:0;cursor:pointer"
              @click.stop
              @dblclick.stop="startCodelistOrdinalEdit(row)"
            >
              <span class="ordinal-cell">{{ row.order_index ?? ($index + 1) }}</span>
            </button>
          </template>
        </el-table-column>
        <el-table-column v-if="editMode" prop="code" label="OID" min-width="100" show-overflow-tooltip />
        <el-table-column prop="name" label="字典名称" :width="codelistNameColWidth" resizable />
        <el-table-column prop="description" label="描述" show-overflow-tooltip />
        <el-table-column label="操作" width="120" fixed="right">
          <template #default="{ row }">
            <el-tooltip content="复制" placement="top">
              <el-button size="small" link :icon="DocumentCopy" aria-label="复制" @click.stop="copyCl(row)" />
            </el-tooltip>
            <el-tooltip content="编辑" placement="top">
              <el-button size="small" link :icon="EditPen" aria-label="编辑" @click.stop="openEditCl(row)" />
            </el-tooltip>
            <el-tooltip content="删除" placement="top">
              <el-button type="danger" size="small" link :icon="Delete" aria-label="删除" @click.stop="delCl(row)" />
            </el-tooltip>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <!-- 右侧：选项列表 -->
    <div style="width:50%;min-width:0;display:flex;flex-direction:column" v-if="selected">
      <div class="list-toolbar">
        <el-tooltip content="新增选项" placement="top">
          <el-button type="primary" size="small" :icon="Plus" aria-label="新增选项" @click="openAddOpt" />
        </el-tooltip>
        <el-tooltip content="批量删除选项" placement="top">
          <el-button type="danger" size="small" :icon="Delete" aria-label="批量删除选项" :disabled="!selOpts.length" @click="batchDelOpt" />
        </el-tooltip>
        <el-input
          v-model="searchOpt"
          placeholder="搜索选项..."
          clearable
          size="small"
          style="width:180px"
        />
        <b>{{ selected.name }}</b>
      </div>
      <!-- 选项列表 -->
      <el-table
        :key="optionsTableKey"
        ref="optionsTableRef"
        :data="visibleOptions"
        size="small"
        border
        style="width:100%"
        height="100%"
        row-key="id"
        :row-class-name="optionsRowClassName"
        @selection-change="r => selOpts = r"
      >
        <el-table-column width="32" v-if="!isOptionsFiltered">
          <template #default><span class="drag-handle" style="cursor:move;color:var(--color-text-muted)" role="button" aria-label="拖拽排序" tabindex="0">☰</span></template>
        </el-table-column>
        <el-table-column type="selection" width="40" />
        <el-table-column label="序号" width="100">
          <template #default="{ row, $index }">
            <el-input-number
              v-if="editingOptionId === row.id"
              ref="optionOrdinalInputRef"
              v-model="editingOptionOrdinal"
              :min="1"
              :max="visibleOptions.length"
              :controls="false"
              size="small"
              style="width:80px"
              @click.stop
              @keyup.enter.stop="commitOptionOrdinalEdit"
              @keydown.esc.stop.prevent="cancelOptionOrdinalEdit"
              @blur="cancelOptionOrdinalEdit"
            />
            <button
              v-else
              type="button"
              style="border:none;background:transparent;padding:0;cursor:pointer"
              @click.stop
              @dblclick.stop="startOptionOrdinalEdit(row)"
            >
              <span class="ordinal-cell">{{ row.order_index ?? ($index + 1) }}</span>
            </button>
          </template>
        </el-table-column>
        <el-table-column v-if="editMode" prop="code" label="OID" width="100" show-overflow-tooltip />
        <el-table-column prop="decode" label="标签" show-overflow-tooltip />
        <el-table-column label="操作" width="90" fixed="right">
          <template #default="{ row }">
            <el-tooltip content="编辑" placement="top">
              <el-button size="small" link :icon="EditPen" aria-label="编辑" @click="openEditOpt(row)" />
            </el-tooltip>
            <el-tooltip content="删除" placement="top">
              <el-button type="danger" size="small" link :icon="Delete" aria-label="删除" @click="delOpt(row)" />
            </el-tooltip>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <!-- 新增字典弹窗 -->
    <el-dialog v-model="showAddCl" title="新增字典" width="360px" :close-on-click-modal="false">
      <el-form :model="clForm" label-width="80px">
        <el-form-item v-if="editMode" label="OID">
          <el-input v-model="clForm.code" @input="clForm.code = toUpperAsciiOid($event)" />
        </el-form-item>
        <el-form-item label="名称"><el-input v-model="clForm.name" /></el-form-item>
        <el-form-item label="描述"><el-input v-model="clForm.description" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showAddCl = false">取消</el-button>
        <el-button type="primary" @click="addCl">确定</el-button>
      </template>
    </el-dialog>

    <!-- 新增选项弹窗 -->
    <el-dialog v-model="showAddOpt" title="新增选项" width="480px" :close-on-click-modal="false">
      <el-form :model="optForm" label-width="100px">
        <el-form-item v-if="editMode" label="OID"><el-input v-model="optForm.code" /></el-form-item>
        <el-form-item label="标签"><el-input v-model="optForm.decode" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showAddOpt = false">取消</el-button>
        <el-button type="primary" @click="addOpt">确定</el-button>
      </template>
    </el-dialog>

    <!-- 编辑字典弹窗 -->
    <el-dialog v-model="showEditCl" title="编辑字典" width="360px" :close-on-click-modal="false">
      <el-form :model="editClForm" label-width="80px">
        <el-form-item v-if="editMode" label="OID">
          <el-input v-model="editClForm.code" @input="editClForm.code = toUpperAsciiOid($event)" />
        </el-form-item>
        <el-form-item label="名称"><el-input v-model="editClForm.name" /></el-form-item>
        <el-form-item label="描述"><el-input v-model="editClForm.description" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showEditCl = false">取消</el-button>
        <el-button type="primary" @click="updateCl">确定</el-button>
      </template>
    </el-dialog>

    <!-- 编辑选项弹窗 -->
    <el-dialog v-model="showEditOpt" title="编辑选项" width="480px" :close-on-click-modal="false">
      <el-form :model="editOptForm" label-width="100px">
        <el-form-item v-if="editMode" label="OID"><el-input v-model="editOptForm.code" /></el-form-item>
        <el-form-item label="标签"><el-input v-model="editOptForm.decode" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showEditOpt = false">取消</el-button>
        <el-button type="primary" @click="updateOpt">确定</el-button>
      </template>
    </el-dialog>
  </div>
</template>
