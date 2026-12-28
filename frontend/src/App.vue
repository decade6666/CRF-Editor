<script setup>
import {
  ref,
  reactive,
  computed,
  watch,
  onMounted,
  onBeforeUnmount,
  provide,
  defineAsyncComponent,
  nextTick,
} from 'vue';
import { ElMessage, ElMessageBox } from 'element-plus';
import {
  Delete,
  DocumentCopy,
  Download,
  Expand,
  Files,
  Folder,
  Loading,
  Monitor,
  Moon,
  Plus,
  Rank,
  RefreshRight,
  Search,
  Setting,
  Sunny,
  Upload,
} from '@element-plus/icons-vue';
import draggable from 'vuedraggable';
import {
  api,
  getAuthHeaders,
  apiUrl,
  getApiSessionGeneration,
  registerMaintenanceOwner,
} from './composables/useApi';
import { getDownloadFilename } from './composables/exportDownloadState';
import { createLazyTabState } from './composables/useLazyTabs';
import { useDesignerFormSelection } from './composables/useDesignerFormSelection';
import { collectColumnWidthOverrides } from './composables/useColumnResize';
import ProjectInfoTab from './components/ProjectInfoTab.vue';
import LoginView from './components/LoginView.vue';
import AdminView from './components/AdminView.vue';
import OrganizationManagementView from './components/OrganizationManagementView.vue';
import SessionTimer from './components/SessionTimer.vue';
import WordImportDialog from './components/WordImportDialog.vue';
import AgentAccessDialog from './components/AgentAccessDialog.vue';
import { useOrderableList } from './composables/useOrderableList';
import { confirmFinalProjectDelete } from './composables/projectDeleteConfirmation';

const VisitsTab = defineAsyncComponent(() => import('./components/VisitsTab.vue'));
const FormDesignerTab = defineAsyncComponent(() => import('./components/FormDesignerTab.vue'));
const FieldsTab = defineAsyncComponent(() => import('./components/FieldsTab.vue'));
const CodelistsTab = defineAsyncComponent(() => import('./components/CodelistsTab.vue'));
const UnitsTab = defineAsyncComponent(() => import('./components/UnitsTab.vue'));
const TemplatePreviewDialog = defineAsyncComponent(() => import('./components/TemplatePreviewDialog.vue'));
const TemplateFieldSearchDialog = defineAsyncComponent(() => import('./components/TemplateFieldSearchDialog.vue'));
const DesignBaselinesView = defineAsyncComponent(() => import('./components/DesignBaselinesView.vue'));

// 登录状态
const isCheckingAuth = ref(!!localStorage.getItem('crf_token'));
const isLoggedIn = ref(false);
// 身份校验保留屏：只在维护（精确 503 代码）或登录状态被替换时出现，绝不打开受保护工作区。
const identityHold = ref(''); // '' | 'maintenance' | 'changed'
const identityHoldMessage = computed(() =>
  identityHold.value === 'maintenance'
    ? '服务暂时不可用，正在进行系统维护。你的登录会话已保留，本次不会自动重试；请在维护结束后手动重新检查，或退出登录。'
    : '登录状态已变化。请手动重新检查以继续，或退出登录。',
);
// 一次身份检查及其紧随的项目读取共用同一份上下文。重登、退出或卸载会使旧请求失效。
let activeIdentityCheck = null;
const MAINTENANCE_CODES = new Set(['recovery_in_progress', 'recovery_blocked']);

function startIdentityCheck() {
  isCheckingAuth.value = true;
  identityHold.value = '';
  activeIdentityCheck = { session: getApiSessionGeneration(), user: {}, maintenance: false };
  return activeIdentityCheck;
}

function ownsSession(check) {
  return check === activeIdentityCheck && check?.session === getApiSessionGeneration();
}

// 同一页面可能在等候回复时被其他标签页换号。绝不据旧回复删除新会话或显示旧项目。
function confirmIdentityCheck(check) {
  if (check !== activeIdentityCheck) return false;
  if (ownsSession(check)) return true;
  if (localStorage.getItem('crf_token')) showIdentityHold('changed');
  else resetSessionState();
  return false;
}

function acceptIdentity(check, authenticated) {
  if (!confirmIdentityCheck(check)) return false;
  if (check.maintenance) {
    showIdentityHold('maintenance');
    return false;
  }
  if (authenticated) {
    currentUser.value = check.user.value;
    rememberUsername();
  }
  return true;
}

// 维护保留屏：保留已存储会话，不展示服务器细节或代码，不打开登录/项目/设置/管理/编辑器。
function showIdentityHold(kind) {
  clearMaintenanceState();
  identityHold.value = kind;
  isLoggedIn.value = false;
  isCheckingAuth.value = false;
  currentUser.value = getEmptyUser();
  closeSelfPasswordDialog();
  showSettings.value = false;
  showImportWordDialog.value = false;
  projects.value = [];
  selectedProject.value = null;
  resetLazyTabs('info');
}

// 维护时不卸载工作区。写入保护直接读取此状态，不能因另一个标签页换号而解除。
const maintenanceHold = ref(null);
const maintenanceDialogRef = ref(null);
const maintenanceCheck = ref(null);
let unregisterMaintenanceOwner;

function handleMaintenanceNotice(code) {
  if (!isLoggedIn.value || isCheckingAuth.value || isAdmin.value) return;
  const previous = maintenanceHold.value;
  // 新通知替换对象，使较早的身份检查失效；不撤销用户正在阅读的退出确认。
  maintenanceHold.value = {
    code,
    // 允许首次通知前的跨页续期；后续通知不能让检查改用另一个会话。
    session: previous?.session ?? getApiSessionGeneration(),
    username: currentUser.value.username,
    confirm: previous?.confirm ?? null,
    status: previous ? '服务仍在维护，请稍后再检查。' : '',
  };
}

function clearMaintenanceState() {
  maintenanceCheck.value = null;
  maintenanceHold.value = null;
}

async function confirmMaintenanceCheck() {
  const hold = maintenanceHold.value;
  if (maintenanceCheck.value) return;
  hold.confirm = null;
  const changed = '登录状态已变化。请确认退出本页后重新验证身份。';
  if (getApiSessionGeneration() !== hold.session) {
    hold.status = changed;
    return;
  }
  maintenanceCheck.value = hold;
  hold.status = '正在检查登录状态…';
  try {
    const me = await api.get('/api/auth/me');
    if (hold !== maintenanceHold.value) return;
    if (getApiSessionGeneration() !== hold.session) {
      hold.status = changed;
    } else if (!me?.username || me.username !== hold.username || me.is_admin !== false) {
      hold.status = '无法确认当前账号，请稍后手动检查。';
    } else {
      clearMaintenanceState();
    }
  } catch {
    // 401 会重置登录；新的维护响应也已经换掉了原提示。
    if (hold === maintenanceHold.value) hold.status = '无法确认登录状态，请稍后手动检查。';
  } finally {
    if (maintenanceCheck.value === hold) maintenanceCheck.value = null;
  }
}

function confirmMaintenanceExit() {
  // 退出只清除打开此工作区的会话，不清除其他标签页在维护提示前后写入的登录。
  if (getApiSessionGeneration() !== activeIdentityCheck.session && localStorage.getItem('crf_token')) {
    showIdentityHold('changed');
    return;
  }
  rememberUsername();
  resetSessionState();
}

function handleMaintenanceBeforeUnload(event) {
  event.preventDefault();
  event.returnValue = '';
}

function stopWorkspaceShortcut(event) {
  if (event.key === 'Escape' || ((event.ctrlKey || event.metaKey) && /^[zy]$/i.test(event.key))) {
    event.preventDefault();
    event.stopImmediatePropagation();
  }
}

function showMaintenanceDialog() {
  const dialog = maintenanceDialogRef.value;
  if (dialog && !dialog.open) {
    dialog.showModal();
    dialog.querySelector('button').focus();
  }
}

watch(
  maintenanceDialogRef,
  (dialog, previous, onCleanup) => {
    if (!dialog) return;
    // 下层设置弹窗可能异步取回焦点。阻止其焦点陷阱在维护期间反复抢占。
    function keepDialogFocus(event) {
      if (dialog.contains(event.target)) return;
      event.stopPropagation();
      if (event.type === 'focusin') dialog.querySelector('button:not(:disabled)').focus();
    }
    document.addEventListener('focusin', keepDialogFocus, true);
    document.addEventListener('focusout', keepDialogFocus, true);
    showMaintenanceDialog();
    window.addEventListener('beforeunload', handleMaintenanceBeforeUnload);
    window.addEventListener('keydown', stopWorkspaceShortcut, true);
    onCleanup(() => {
      document.removeEventListener('focusin', keepDialogFocus, true);
      document.removeEventListener('focusout', keepDialogFocus, true);
      window.removeEventListener('beforeunload', handleMaintenanceBeforeUnload);
      window.removeEventListener('keydown', stopWorkspaceShortcut, true);
    });
  },
  { flush: 'post' },
);

function getEmptyUser() {
  return { username: '', is_admin: false };
}

function rememberUsername(username = currentUser.value.username) {
  const normalized = String(username || '').trim();
  if (normalized) localStorage.setItem('crf_last_username', normalized);
}

function resetSessionState() {
  api.clearAllCache();
  localStorage.removeItem('crf_token');
  isLoggedIn.value = false;
  isCheckingAuth.value = false;
  closeSelfPasswordDialog();
  showSettings.value = false;
  showImportWordDialog.value = false;
  projects.value = [];
  selectedProject.value = null;
  resetLazyTabs('info');
  clearMaintenanceState();
  identityHold.value = '';
  activeIdentityCheck = null;
  currentUser.value = getEmptyUser();
}

async function onLoginSuccess() {
  const check = startIdentityCheck();
  const authenticated = await loadMe();
  if (!acceptIdentity(check, authenticated)) return;
  if (!authenticated) {
    resetSessionState();
    return;
  }
  isLoggedIn.value = true;
  isCheckingAuth.value = false;
  if (isAdmin.value) {
    selectedProject.value = null;
    projects.value = [];
    return;
  }
  try {
    await loadProjects({ startup: true });
  } finally {
    confirmIdentityCheck(check);
  }
}

function logout() {
  rememberUsername();
  resetSessionState();
  ElMessage.success('已退出登录');
}

function handleAuthExpired() {
  rememberUsername();
  resetSessionState();
}

// 当前用户信息
const currentUser = ref(getEmptyUser());
const isAdmin = computed(() => currentUser.value.is_admin);
const activeAdminPage = ref('users'); // users | orgs | archives

// 成功响应只写入本次检查的局部暂存，调用方确认会话归属后才发布到页面。
async function loadMe() {
  const check = activeIdentityCheck;
  try {
    const currentUser = check.user;
    currentUser.value = await api.get('/api/auth/me').catch((error) => {
      check.maintenance = error?.status === 503 && MAINTENANCE_CODES.has(error.code);
      throw error;
    });
    return true;
  } catch {
    if (check === activeIdentityCheck) currentUser.value = getEmptyUser();
    return false;
  }
}

// 项目数据
const projects = ref([]);
const selectedProject = ref(null);
const { activeTab, activateTab, isTabActivated, reset: resetLazyTabs } = createLazyTabState('info');
// 选项页签上下文计数（CL-1/F2）：项目变化与选项页签的进入/离开（含同一调度批次内 A→B→A、
// 隐藏→显示的中间态）由宿主在自己 reactive 源上逐次计数并单调转发；子组件的 prop 层会把
// 同批次中间态坍缩成最终值，无法自行察觉，必须依赖该计数同步失效在途读取。sync flush 只做
// 轻量计数，不发请求；与选项页无关的页签互切不计数。
const codelistContextVersion = ref(0);
watch(
  [() => selectedProject.value?.id, activeTab],
  ([pid, tab], [prevPid, prevTab]) => {
    if (pid !== prevPid || tab === 'codelists' || prevTab === 'codelists') codelistContextVersion.value += 1;
  },
  { flush: 'sync' },
);
const formDesignerTabRef = ref(null);
const { requestFormSelection } = useDesignerFormSelection(formDesignerTabRef);
const showCreateProject = ref(false);
const newProject = reactive({ name: '', version: '1.0', db_type: '其他' });
const copyingProjectId = ref(null);

const { dragging: draggingProjects, handleDragEnd: handleProjectDragEnd } = useOrderableList('/api/projects/reorder');

let projectListRead = 0;
let installedProjectListRead = 0;

function isManualListReadCurrent(read) {
  return (
    isLoggedIn.value &&
    read.id === projectListRead &&
    read.check === activeIdentityCheck &&
    read.session === getApiSessionGeneration() &&
    read.selectedId === (selectedProject.value?.id ?? null)
  );
}

async function loadProjects({ startup = isCheckingAuth.value, manualRead = null } = {}) {
  const readId = ++projectListRead;
  if (manualRead) {
    manualRead.id = readId;
    manualRead.check = activeIdentityCheck;
    manualRead.session = getApiSessionGeneration();
    manualRead.selectedId = selectedProject.value?.id ?? null;
  }
  if (isAdmin.value) {
    projects.value = [];
    selectedProject.value = null;
    return;
  }
  const check = activeIdentityCheck;
  // 启动读取绑定身份检查；普通刷新绑定发出请求时的会话，允许其他标签页续期后再次刷新。
  const session = startup ? check.session : getApiSessionGeneration();
  const isCurrent = () => check === activeIdentityCheck && session === getApiSessionGeneration();
  const list = await api.get('/api/projects').catch((error) => {
    // 只忽略过期的启动读取。其他调用方仍需知道刷新失败，不能继续执行后续操作。
    if (!startup || isCurrent()) throw error;
  });
  if (!isCurrent()) return;
  if (manualRead) {
    if (!isManualListReadCurrent(manualRead)) return;
  } else if (readId <= installedProjectListRead) {
    return;
  }
  projects.value = list;
  installedProjectListRead = readId;
}

async function restoreSession() {
  const hasToken = !!localStorage.getItem('crf_token');
  if (!hasToken) {
    isLoggedIn.value = false;
    isCheckingAuth.value = false;
    return;
  }
  const check = startIdentityCheck();
  const authenticated = await loadMe();
  if (!acceptIdentity(check, authenticated)) return;
  if (!authenticated) {
    resetSessionState();
    return;
  }
  isLoggedIn.value = true;
  try {
    if (!isAdmin.value) await loadProjects();
  } finally {
    if (confirmIdentityCheck(check)) isCheckingAuth.value = false;
  }
}

function recheckIdentity() {
  if (isCheckingAuth.value) return;
  identityHold.value = '';
  return restoreSession();
}

function logoutFromHold() {
  rememberUsername();
  resetSessionState();
}

async function onProjectDragEnd() {
  await handleProjectDragEnd(projects.value, loadProjects, (err) => ElMessage.error(err.message));
}
onMounted(async () => {
  window.addEventListener('crf:auth-expired', handleAuthExpired);
  unregisterMaintenanceOwner = registerMaintenanceOwner({
    notify: handleMaintenanceNotice,
    heldCode: () => maintenanceHold.value?.code,
  });
  await restoreSession();
});

onBeforeUnmount(() => {
  activeIdentityCheck = null;
  unregisterMaintenanceOwner?.();
  unregisterMaintenanceOwner = null;
  clearMaintenanceState();
  window.removeEventListener('crf:auth-expired', handleAuthExpired);
});

// 全局刷新信号：子组件 inject 后 watch 此值来重载数据
const refreshKey = ref(0);
provide('refreshKey', refreshKey);

// 编辑模式（持久化，默认关闭）
const editMode = ref(localStorage.getItem('crf_edit_mode') === 'true');
const ADVANCED_EDIT_TABS = new Set(['codelists', 'units', 'fields']);
watch(editMode, (v) => {
  localStorage.setItem('crf_edit_mode', String(v));
  if (!v && ADVANCED_EDIT_TABS.has(activeTab.value)) resetLazyTabs('info');
});
provide('editMode', editMode);

// 当前项目数据库类型（字段库 / 设计器注入；缺省「其他」）
const projectDbType = computed(() => selectedProject.value?.db_type || '其他');
provide('projectDbType', projectDbType);

async function handleRefresh() {
  if (maintenanceHold.value) return;
  api.clearAllCache();
  refreshKey.value++;
  const manualRead = { id: 0, check: null, session: 0, selectedId: null };
  await loadProjects({ startup: false, manualRead }).then(
    () => {
      if (!isManualListReadCurrent(manualRead)) return;
      ElMessage.success(manualRead.selectedId == null ? '数据已刷新' : '项目列表已更新');
    },
    (error) => {
      if (!isManualListReadCurrent(manualRead)) return;
      if (error?.status === 401) return;
      if (error?.status === 503 && MAINTENANCE_CODES.has(error.code)) {
        ElMessage.error('服务正在维护，项目列表暂未刷新，请稍后手动重试');
        return;
      }
      ElMessage.error('项目列表刷新失败，请稍后手动重试');
    },
  );
}

async function selectProject(p) {
  if (maintenanceHold.value) return;
  if (selectedProject.value?.id === p.id) return;
  if (isTabActivated('designer') && formDesignerTabRef.value?.canLeaveProject) {
    const canLeave = await formDesignerTabRef.value.canLeaveProject();
    if (!canLeave) return;
    if (maintenanceHold.value) return;
  }
  selectedProject.value = p;
  resetLazyTabs('info');
}

// 切换Tab时刷新相关数据
watch(activeTab, (newTab) => {
  // 字段页与表单设计页共用字段定义数据；两者互相切换时都刷新，避免字段库看到过期缓存。
  if (newTab === 'fields' || newTab === 'designer') {
    api.invalidateCache(`/api/projects/${selectedProject.value?.id}/field-definitions`);
    refreshKey.value++;
  }
});

async function onMainTabBeforeLeave(activeName, oldActiveName) {
  if (
    oldActiveName === 'designer' &&
    isTabActivated('designer') &&
    formDesignerTabRef.value?.canLeaveTab
  ) {
    return await formDesignerTabRef.value.canLeaveTab();
  }
  return true;
}

function onMainTabChange(name) {
  activateTab(name);
}

function onProjectUpdated(p) {
  selectedProject.value = p;
  const idx = projects.value.findIndex((x) => x.id === p.id);
  if (idx >= 0) projects.value[idx] = p;
}

async function createProject() {
  if (!newProject.name) return ElMessage.warning('请输入项目名称');
  try {
    const p = await api.post('/api/projects', { ...newProject });
    projects.value.push(p);
    showCreateProject.value = false;
    newProject.name = '';
    selectProject(p);
  } catch (e) {
    ElMessage.error(e.message);
  }
}

async function deleteProject(p) {
  try {
    await ElMessageBox.confirm(`删除项目 "${p.name}"？删除后如需恢复，请联系管理员。`, '确认', { type: 'warning' });
    await confirmFinalProjectDelete(ElMessageBox.confirm, { projectName: p.name, recoverable: true });
    await api.del(`/api/projects/${p.id}`);
    if (selectedProject.value?.id === p.id) {
      selectedProject.value = null;
    }
    loadProjects();
  } catch (e) {
    if (e !== 'cancel') ElMessage.error('删除失败: ' + e.message);
  }
}

async function copyProject(p) {
  copyingProjectId.value = p.id;
  try {
    const copied = await api.post(`/api/projects/${p.id}/copy`, {});
    await loadProjects();
    selectProject(copied);
    ElMessage.success('项目复制成功');
  } catch (e) {
    ElMessage.error('项目复制失败: ' + e.message);
  } finally {
    copyingProjectId.value = null;
  }
}

const exportWordLoading = ref(false);

// collectColumnWidthOverrides 已集中到 useColumnResize.js（R4），App 仅保留导出时的调用。

async function exportWord(annotated = false) {
  if (!selectedProject.value || exportWordLoading.value) return;
  exportWordLoading.value = true;
  try {
    // 收集列宽覆盖配置
    const forms = formDesignerTabRef.value?.getForms?.() || [];
    const columnWidthOverrides = collectColumnWidthOverrides(forms);

    const response = await fetch(apiUrl(`/api/projects/${selectedProject.value.id}/export/word`), {
      method: 'POST',
      headers: {
        ...getAuthHeaders(),
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({ column_width_overrides: columnWidthOverrides, annotated }),
    });
    if (!response.ok) {
      const err = await response.json().catch(() => ({}));
      return ElMessage.error('导出失败: ' + (err.detail || '未知错误'));
    }
    const blob = await response.blob();
    const contentDisposition = response.headers.get('content-disposition');
    const fallbackFilename = `${selectedProject.value.name}_${annotated ? 'aCRF' : 'CRF'}.docx`;
    const filename = getDownloadFilename(contentDisposition, fallbackFilename);
    const objectUrl = window.URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = objectUrl;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    window.URL.revokeObjectURL(objectUrl);
    ElMessage.success('导出成功');
  } catch (e) {
    ElMessage.error('导出失败: ' + e.message);
  } finally {
    exportWordLoading.value = false;
  }
}

function onExportCommand(command) {
  if (command === 'ecrf') {
    exportWord();
  } else if (command === 'acrf') {
    exportWord(true);
  }
}

async function _blobDownload(url, fallbackFilename) {
  const response = await fetch(apiUrl(url), { headers: getAuthHeaders() });
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(err.detail || '未知错误');
  }
  const blob = await response.blob();
  const contentDisposition = response.headers.get('content-disposition');
  const filename = getDownloadFilename(contentDisposition, fallbackFilename);
  const objectUrl = window.URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = objectUrl;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  window.URL.revokeObjectURL(objectUrl);
}

async function exportFullDatabase() {
  const exportUrl = isAdmin.value ? '/api/export/database' : '/api/projects/export/database';
  const dialogTitle = '导出所有项目';
  const dialogMessage = isAdmin.value
    ? '将导出所有项目数据库文件，是否继续？'
    : '将导出当前账号名下的全部项目，是否继续？';
  const fallbackFilename = isAdmin.value ? 'crf_editor_full.db' : `${currentUser.value.username || 'my'}_projects.db`;

  try {
    await ElMessageBox.confirm(dialogMessage, dialogTitle, { type: 'info' });
  } catch {
    return;
  }
  try {
    await _blobDownload(exportUrl, fallbackFilename);
    ElMessage.success('数据库导出成功');
  } catch (e) {
    ElMessage.error('导出失败: ' + e.message);
  }
}

async function exportProjectDatabase() {
  if (!selectedProject.value) return;
  const name = selectedProject.value.name;
  try {
    await ElMessageBox.confirm(`将导出项目「${name}」的数据库，是否继续？`, '导出当前项目', { type: 'info' });
  } catch {
    return;
  }
  try {
    await _blobDownload(`/api/projects/${selectedProject.value.id}/export/database`, `${name}_template.db`);
    ElMessage.success('项目数据库导出成功');
  } catch (e) {
    ElMessage.error('导出失败: ' + e.message);
  }
}

// 导入项目（统一入口，自动检测单项目/多项目）
const importProjectInput = ref(null);
const importProjectLoading = ref(false);

function triggerImportProject() {
  if (maintenanceHold.value) return;
  importProjectInput.value?.click();
}

async function handleImportProject(e) {
  const file = e.target.files?.[0];
  if (!file) return;
  e.target.value = '';
  if (maintenanceHold.value) return;
  importProjectLoading.value = true;
  try {
    const form = new FormData();
    form.append('file', file);
    const resp = await fetch(apiUrl('/api/projects/import/auto'), {
      method: 'POST',
      headers: getAuthHeaders(),
      body: form,
    });
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.detail || '导入失败');
    const names = data.imported.map((p) => p.name).join('、');
    const renamedInfo = data.renamed.length
      ? `\n重命名：${data.renamed.map((r) => `${r.original} → ${r.new}`).join('、')}`
      : '';
    if (data.count === 1) {
      ElMessage.success(`导入成功：${names}`);
    } else {
      ElMessageBox.alert(`导入 ${data.count} 个项目：${names}${renamedInfo}`, '导入结果', { type: 'success' });
    }
    api.clearAllCache();
    loadProjects();
  } catch (err) {
    ElMessage.error('导入失败: ' + err.message);
  } finally {
    importProjectLoading.value = false;
  }
}

// 设置弹窗
const showSettings = ref(false);
const settingsUserInitial = computed(() => Array.from(currentUser.value.username || '?')[0].toUpperCase());
const editModeOptions = [
  { label: '基础', value: false },
  { label: '完全', value: true },
];
const themeOptions = [
  { label: '浅色', value: false },
  { label: '深色', value: true },
];
const settingsForm = reactive({
  template_path: '',
});
const showSelfPasswordDialog = ref(false);
const selfPasswordSaving = ref(false);
const selfPasswordForm = reactive({
  current_password: '',
  new_password: '',
  confirm_new_password: '',
});

function resetSelfPasswordForm() {
  selfPasswordForm.current_password = '';
  selfPasswordForm.new_password = '';
  selfPasswordForm.confirm_new_password = '';
}

function openSelfPasswordDialog() {
  resetSelfPasswordForm();
  showSelfPasswordDialog.value = true;
}

function closeSelfPasswordDialog() {
  showSelfPasswordDialog.value = false;
  selfPasswordSaving.value = false;
  resetSelfPasswordForm();
}

async function submitSelfPasswordChange() {
  if (selfPasswordForm.new_password !== selfPasswordForm.confirm_new_password) {
    ElMessage.error('新密码与确认新密码不一致');
    return;
  }
  selfPasswordSaving.value = true;
  try {
    await api.put('/api/auth/me/password', {
      current_password: selfPasswordForm.current_password,
      new_password: selfPasswordForm.new_password,
    });
    ElMessage.success('密码修改成功，请重新登录');
    closeSelfPasswordDialog();
    rememberUsername();
    resetSessionState();
  } catch (e) {
    if (e.status !== 401) ElMessage.error(e.message);
  } finally {
    selfPasswordSaving.value = false;
  }
}

function resetSettingsForm() {
  settingsForm.template_path = '';
}

async function openSettings() {
  showSettings.value = true;
  closeSelfPasswordDialog();
  resetSettingsForm();
  if (!isAdmin.value) return;
  try {
    const data = await api.get('/api/settings');
    settingsForm.template_path = data.template_path || '';
  } catch (e) {
    ElMessage.error('加载设置失败: ' + e.message);
  }
}

async function saveSettings() {
  if (!isAdmin.value) {
    showSettings.value = false;
    return;
  }
  try {
    await api.put('/api/settings', {
      template_path: settingsForm.template_path,
    });
    ElMessage.success('设置已保存');
    showSettings.value = false;
  } catch (e) {
    ElMessage.error('保存失败: ' + e.message);
  }
}

// Agent 授权：设置弹窗内的当前项目入口，首次有效打开才挂载复用窗口；
// 关闭设置、项目 id 变化（切换/删除）、退出或会话过期即卸载，在途响应随实例作废。
const showAgentAccess = ref(false);
const agentAccessMounted = ref(false);
const agentAccessProjectId = computed(() => {
  const projectId = selectedProject.value?.id;
  return isLoggedIn.value && !isAdmin.value && Number.isInteger(projectId) ? projectId : null;
});

function openAgentAccess() {
  agentAccessMounted.value = true;
  showAgentAccess.value = true;
}

function resetAgentAccess() {
  showAgentAccess.value = false;
  agentAccessMounted.value = false;
}

watch([showSettings, agentAccessProjectId], resetAgentAccess);

// 导入模板
const showImport = ref(false);
const importLoading = ref(false);
const importProjects = ref([]);
const importSelectedForms = ref([]); // 选中的表单 id 列表
// 树节点选中信息（用于定位 source_project_id）
const importTreeCheckedForms = ref([]); // [{projectId, formId, formName}]
// 预览对话框
const showTemplatePreview = ref(false);
const hasOpenedTemplatePreview = ref(false);
const templatePreviewFormId = ref(null);
const templatePreviewFormName = ref('');

// 模板字段查询（非模态、可拖拽；关闭后保留关键词与结果，会话内仅首次加载）
const showTemplateFieldSearch = ref(false);
const hasOpenedTemplateFieldSearch = ref(false);

async function openTemplateFieldSearch() {
  hasOpenedTemplateFieldSearch.value = true;
  if (showTemplateFieldSearch.value) {
    // 已打开时先关再开：重新获取顶层 z-index，让面板回到后开的全屏设计器之上
    showTemplateFieldSearch.value = false;
    await nextTick();
  }
  showTemplateFieldSearch.value = true;
}

watch(editMode, (enabled) => {
  if (!enabled) showTemplateFieldSearch.value = false;
});

// 将后端返回的项目+表单数据转换为 el-tree 所需格式
function buildImportTreeData(projects) {
  return projects.map((p) => ({
    id: `proj_${p.id}`,
    label: `${p.name}（v${p.version}，${p.forms.length} 个表单）`,
    projectId: p.id,
    isProject: true,
    children: p.forms.map((f) => ({
      id: `form_${f.id}`,
      label: f.name,
      formId: f.id,
      projectId: p.id,
      isForm: true,
    })),
  }));
}
const importTreeData = ref([]);

async function openImportDialog() {
  importProjects.value = [];
  importTreeData.value = [];
  importSelectedForms.value = [];
  importTreeCheckedForms.value = [];
  showImport.value = true;
  importLoading.value = true;
  try {
    const data = await api.post(`/api/projects/${selectedProject.value.id}/import-template`);
    importProjects.value = data.projects || [];
    importTreeData.value = buildImportTreeData(importProjects.value);
  } catch (e) {
    ElMessage.error('加载模板失败: ' + e.message);
    showImport.value = false;
  } finally {
    importLoading.value = false;
  }
}

function handleImportTreeCheck(node, { checkedNodes }) {
  // 只收集叶子节点（表单）
  const forms = checkedNodes.filter((n) => n.isForm);
  importSelectedForms.value = forms.map((n) => n.formId);
  importTreeCheckedForms.value = forms;
}

function openTemplatePreview(node) {
  if (!node.isForm) return;
  templatePreviewFormId.value = node.formId;
  templatePreviewFormName.value = node.label;
  hasOpenedTemplatePreview.value = true;
  showTemplatePreview.value = true;
}

// 从选中的表单中推断 source_project_id（取第一个选中表单所属项目）
function getSourceProjectId() {
  if (!importTreeCheckedForms.value.length) return null;
  return importTreeCheckedForms.value[0].projectId;
}

async function executeImport() {
  if (!importSelectedForms.value.length) return;
  const sourceProjectId = getSourceProjectId();
  if (!sourceProjectId) return;
  const targetProjectId = selectedProject.value?.id;
  if (targetProjectId == null) return;
  importLoading.value = true;
  try {
    const data = await api.post(`/api/projects/${targetProjectId}/import-template/execute`, {
      source_project_id: sourceProjectId,
      form_ids: importSelectedForms.value,
    });
    ElMessage.success(`导入成功：${data.imported_form_count}个表单`);
    showImport.value = false;
    api.clearAllCache();
    refreshKey.value++;
    // 展示交接只属于发起导入的项目：迟到的成功不得在切换后的工作区选中表单。
    try {
      const importedFormIds = Array.isArray(data.imported_form_ids) ? data.imported_form_ids : [];
      const firstImportedId = importedFormIds.length ? importedFormIds[0] : null;
      if (firstImportedId != null && selectedProject.value?.id === targetProjectId) {
        await requestFormSelection(firstImportedId);
      }
    } catch (e) {
      // 写入已成功：展示失败必须与导入失败区分，避免诱导重复导入。
      ElMessage.error('导入已完成，但展示新表单失败: ' + e.message);
    }
  } catch (e) {
    ElMessage.error('导入失败: ' + e.message);
  } finally {
    importLoading.value = false;
  }
}

// 导入Word
const showImportWordDialog = ref(false);

function openImportWordDialog() {
  showImportWordDialog.value = true;
}

// Step 3：跳转到表单设计页并选中该表单
async function openDesignerForImportedForm(formId) {
  showImportWordDialog.value = false;
  activateTab('designer');
  activeTab.value = 'designer';
  await nextTick();
  await requestFormSelection(formId);
}

// 暗色模式（持久化）
const isDark = ref(localStorage.getItem('crf_theme') === 'dark');

function applyTheme() {
  document.documentElement.classList.toggle('dark', isDark.value);
  document.documentElement.setAttribute('data-theme', isDark.value ? 'dark' : 'light');
}

function setTheme(value) {
  isDark.value = !!value;
  localStorage.setItem('crf_theme', isDark.value ? 'dark' : 'light');
  applyTheme();
}

function toggleTheme() {
  setTheme(!isDark.value);
}

onMounted(() => {
  applyTheme();
});

// 侧边栏折叠
const isCollapsed = ref(false);

// 侧边栏宽度拖拽（持久化）
const sidebarWidth = ref(parseInt(localStorage.getItem('crf_sidebarWidth')) || 220);
const isResizing = ref(false);
watch(sidebarWidth, (v) => localStorage.setItem('crf_sidebarWidth', v));

function startResize(e) {
  if (isCollapsed.value) return;
  isResizing.value = true;
  const startX = e.clientX,
    startW = sidebarWidth.value;
  function onMove(e) {
    sidebarWidth.value = Math.max(120, Math.min(400, startW + e.clientX - startX));
  }
  function onUp() {
    isResizing.value = false;
    document.removeEventListener('mousemove', onMove);
    document.removeEventListener('mouseup', onUp);
  }
  document.addEventListener('mousemove', onMove);
  document.addEventListener('mouseup', onUp);
}
</script>

<template>
  <div v-if="isCheckingAuth" class="auth-loading" aria-live="polite">
    <el-icon class="is-loading" size="24px"><Loading /></el-icon>
    <span>正在验证登录状态...</span>
  </div>
  <div v-else-if="identityHold" class="recovery-hold" role="status" aria-live="polite">
    <div class="recovery-hold-card">
      <h1 class="recovery-hold-title">暂时无法进入</h1>
      <p class="recovery-hold-text">{{ identityHoldMessage }}</p>
      <div class="recovery-hold-actions">
        <el-button type="primary" @click="recheckIdentity">重新检查</el-button>
        <el-button @click="logoutFromHold">退出登录</el-button>
      </div>
    </div>
  </div>
  <LoginView v-else-if="!isLoggedIn" @login-success="onLoginSuccess" />
  <template v-else-if="isAdmin">
    <div class="header">
      <div class="header-left">
        <h1>CRF编辑器</h1>
        <el-button class="header-icon-btn" text circle aria-label="打开设置" title="设置" @click="openSettings"
          ><el-icon aria-hidden="true"><Setting /></el-icon
        ></el-button>
        <el-button
          class="header-icon-btn"
          text
          circle
          :title="isDark ? '切换到浅色模式' : '切换到暗色模式'"
          :aria-label="isDark ? '切换到浅色模式' : '切换到暗色模式'"
          @click="toggleTheme"
        >
          <el-icon aria-hidden="true"><Moon v-if="!isDark" /><Sunny v-else /></el-icon>
        </el-button>
      </div>
      <div class="header-right-group">
        <SessionTimer />
      </div>
    </div>
    <div class="admin-shell">
      <div class="admin-nav">
        <el-radio-group v-model="activeAdminPage" size="small">
          <el-radio-button value="users">用户管理</el-radio-button>
          <el-radio-button value="orgs">机构管理</el-radio-button>
          <el-radio-button value="archives">备份与留档</el-radio-button>
        </el-radio-group>
      </div>
      <KeepAlive>
        <AdminView v-if="activeAdminPage === 'users'" @logout="logout" />
        <OrganizationManagementView v-else-if="activeAdminPage === 'orgs'" />
        <DesignBaselinesView v-else />
      </KeepAlive>
    </div>
  </template>
  <template v-else>
    <!-- 头部 -->
    <div class="header">
      <div class="header-left">
        <h1 v-if="!isCollapsed">CRF编辑器</h1>
        <el-button
          v-else
          class="header-icon-btn"
          text
          circle
          aria-label="展开侧边栏"
          title="展开侧边栏"
          @click="isCollapsed = false"
        >
          <el-icon aria-hidden="true"><Expand /></el-icon>
        </el-button>
        <el-button class="header-icon-btn" text circle aria-label="刷新数据" title="刷新数据" @click="handleRefresh"
          ><el-icon aria-hidden="true"><RefreshRight /></el-icon
        ></el-button>
        <el-button class="header-icon-btn" text circle aria-label="打开设置" title="设置" @click="openSettings"
          ><el-icon aria-hidden="true"><Setting /></el-icon
        ></el-button>
        <el-button
          v-if="editMode"
          class="header-icon-btn"
          text
          circle
          aria-label="模板字段查询"
          title="模板字段查询"
          @click="openTemplateFieldSearch"
          ><el-icon aria-hidden="true"><Search /></el-icon
        ></el-button>
        <el-button
          class="header-icon-btn"
          text
          circle
          :title="isDark ? '切换到浅色模式' : '切换到暗色模式'"
          :aria-label="isDark ? '切换到浅色模式' : '切换到暗色模式'"
          @click="toggleTheme"
        >
          <el-icon aria-hidden="true"><Moon v-if="!isDark" /><Sunny v-else /></el-icon>
        </el-button>
      </div>
      <div class="header-right-group">
        <div class="header-right">
          <el-dropdown v-if="selectedProject" trigger="hover" :disabled="exportWordLoading" @command="onExportCommand">
            <el-button type="warning" size="small" :loading="exportWordLoading" aria-label="导出">导出Word</el-button>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item command="ecrf">导出eCRF</el-dropdown-item>
                <el-dropdown-item command="acrf">导出aCRF</el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>
        <SessionTimer />
      </div>
    </div>

    <!-- 主体布局 -->
    <div class="main">
      <!-- 侧边栏 -->
      <div
        class="sidebar"
        :class="{ collapsed: isCollapsed }"
        :style="{ width: isCollapsed ? '0px' : sidebarWidth + 'px' }"
      >
        <!-- eslint-disable-next-line vue/attributes-order -->
        <div class="sidebar-content" v-show="!isCollapsed">
          <div class="sidebar-header">
            <span>项目列表</span>
            <el-button type="primary" size="small" circle title="新建项目" @click="showCreateProject = true"
              ><el-icon><Plus /></el-icon
            ></el-button>
          </div>
          <div class="project-list">
            <draggable
              v-model="projects"
              item-key="id"
              handle=".drag-handle"
              @start="draggingProjects = true"
              @end="onProjectDragEnd"
            >
              <template #item="{ element: p }">
                <div class="project-item" :class="{ active: selectedProject?.id === p.id }">
                  <span class="drag-handle" aria-hidden="true">
                    <el-icon><Rank /></el-icon>
                  </span>
                  <button
                    class="project-select-btn"
                    type="button"
                    :aria-current="selectedProject?.id === p.id ? 'true' : undefined"
                    @click="selectProject(p)"
                  >
                    <span class="project-item-main">
                      <el-icon aria-hidden="true"><Files /></el-icon>
                      <span class="project-item-name">{{ p.name }}</span>
                    </span>
                  </button>
                  <div class="project-actions">
                    <el-button
                      class="project-action-btn project-action-btn--copy"
                      link
                      :loading="copyingProjectId === p.id"
                      aria-label="复制项目"
                      title="复制项目"
                      @click.stop="copyProject(p)"
                    >
                      <el-icon aria-hidden="true"><DocumentCopy /></el-icon>
                    </el-button>
                    <el-button
                      class="project-action-btn project-action-btn--delete"
                      link
                      type="danger"
                      aria-label="删除项目"
                      title="删除项目"
                      @click.stop="deleteProject(p)"
                    >
                      <el-icon aria-hidden="true"><Delete /></el-icon>
                    </el-button>
                  </div>
                </div>
              </template>
            </draggable>
          </div>
        </div>
      </div>
      <button
        v-if="!isCollapsed"
        type="button"
        class="sidebar-resizer"
        :class="{ dragging: isResizing }"
        aria-label="调整侧边栏宽度"
        @mousedown="startResize"
      ></button>

      <!-- 内容区 -->
      <div class="content">
        <div v-if="!selectedProject" class="empty-tip">
          <div class="empty-state">
            <el-icon size="64px" color="var(--color-text-muted)"><Monitor /></el-icon>
            <h3>欢迎使用 CRF 编辑器</h3>
            <p>请从左侧选择一个项目开始编辑，或新建一个项目</p>
            <el-button type="primary" plain @click="showCreateProject = true">新建项目</el-button>
          </div>
        </div>
        <template v-else>
          <!-- eslint-disable vue/attributes-order -->
          <el-tabs
            class="main-content-tabs"
            v-model="activeTab"
            style="height: 100%; display: flex; flex-direction: column"
            :before-leave="onMainTabBeforeLeave"
            @tab-change="onMainTabChange"
          >
            <!-- eslint-enable vue/attributes-order -->
            <el-tab-pane label="项目信息" name="info">
              <div class="content-inner"><ProjectInfoTab :project="selectedProject" @updated="onProjectUpdated" /></div>
            </el-tab-pane>
            <el-tab-pane v-if="editMode" label="选项" name="codelists">
              <div v-if="isTabActivated('codelists')" class="content-inner">
                <CodelistsTab :project-id="selectedProject.id" :active="activeTab === 'codelists'" :context-version="codelistContextVersion" />
              </div>
            </el-tab-pane>
            <el-tab-pane v-if="editMode" label="单位" name="units">
              <div v-if="isTabActivated('units')" class="content-inner">
                <UnitsTab :project-id="selectedProject.id" />
              </div>
            </el-tab-pane>
            <el-tab-pane v-if="editMode" label="字段" name="fields">
              <div v-if="isTabActivated('fields')" class="content-inner">
                <FieldsTab :project-id="selectedProject.id" />
              </div>
            </el-tab-pane>
            <el-tab-pane label="表单" name="designer">
              <div v-if="isTabActivated('designer')" class="content-inner">
                <FormDesignerTab
                  ref="formDesignerTabRef"
                  :project-id="selectedProject.id"
                  @import-template="openImportDialog"
                  @open-template-field-search="openTemplateFieldSearch"
                />
              </div>
            </el-tab-pane>
            <el-tab-pane label="访视" name="visits">
              <div v-if="isTabActivated('visits')" class="content-inner">
                <VisitsTab :project-id="selectedProject.id" workspace="list" />
              </div>
            </el-tab-pane>
            <el-tab-pane label="访视流程" name="visitflow">
              <div v-if="isTabActivated('visitflow')" class="content-inner">
                <VisitsTab :project-id="selectedProject.id" workspace="flow" />
              </div>
            </el-tab-pane>
          </el-tabs>
        </template>
      </div>
    </div>

    <!-- 新建项目弹窗 -->
    <el-dialog v-model="showCreateProject" title="新建项目" width="400px" :close-on-click-modal="false">
      <el-form :model="newProject" label-width="90px">
        <el-form-item label="项目名称"><el-input v-model="newProject.name" /></el-form-item>
        <el-form-item label="版本号"><el-input v-model="newProject.version" /></el-form-item>
        <el-form-item label="数据库类型">
          <el-radio-group v-model="newProject.db_type">
            <el-radio label="赛美斯">赛美斯</el-radio>
            <el-radio label="其他">其他</el-radio>
          </el-radio-group>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showCreateProject = false">取消</el-button>
        <el-button type="primary" @click="createProject">确定</el-button>
      </template>
    </el-dialog>

    <!-- 导入模板弹窗 -->
    <el-dialog v-model="showImport" title="导入模板" width="560px" :close-on-click-modal="false">
      <div v-if="importLoading" style="text-align: center; padding: 30px 0">
        <el-icon class="is-loading" size="24px"><Loading /></el-icon> 加载中...
      </div>
      <template v-else>
        <p style="margin-bottom: 12px; color: var(--color-text-secondary)">请选择需要导入的表单：</p>
        <el-tree
          :data="importTreeData"
          show-checkbox
          node-key="id"
          :props="{ label: 'label', children: 'children' }"
          style="
            max-height: 400px;
            overflow-y: auto;
            border: 1px solid var(--color-border);
            border-radius: 4px;
            padding: 8px;
          "
          @check="handleImportTreeCheck"
        >
          <template #default="{ node, data }">
            <span style="flex: 1">{{ node.label }}</span>
            <el-button v-if="data.isForm" size="small" text type="primary" @click.stop="openTemplatePreview(data)"
              >预览</el-button
            >
          </template>
        </el-tree>
        <div
          v-if="importTreeData.length === 0"
          style="color: var(--color-text-muted); text-align: center; padding: 20px 0"
        >
          模板库中没有项目
        </div>
      </template>
      <template #footer>
        <el-button @click="showImport = false">取消</el-button>
        <el-button type="primary" :disabled="importSelectedForms.length === 0" @click="executeImport"
          >确认导入</el-button
        >
      </template>
    </el-dialog>

    <!-- 模板预览对话框 -->
    <TemplatePreviewDialog
      v-if="hasOpenedTemplatePreview"
      v-model="showTemplatePreview"
      :project-id="selectedProject?.id"
      :form-id="templatePreviewFormId"
      :form-name="templatePreviewFormName"
    />

    <!-- 模板字段查询对话框 -->
    <TemplateFieldSearchDialog v-if="hasOpenedTemplateFieldSearch" v-model="showTemplateFieldSearch" />

    <!-- 导入Word弹窗（v-model + 只读 projectId；projectId 可为 null 时仍挂载） -->
    <WordImportDialog
      v-model="showImportWordDialog"
      :project-id="selectedProject?.id ?? null"
      @open-designer="openDesignerForImportedForm"
    />

    <!-- 维护保护：原生模态对话框覆盖仍挂载的工作区与传送弹层；禁止 Esc 关闭，保留草稿。 -->
    <dialog
      v-if="maintenanceHold"
      ref="maintenanceDialogRef"
      class="recovery-maintenance-dialog"
      closedby="none"
      aria-modal="true"
      aria-labelledby="recovery-maintenance-title"
      aria-describedby="recovery-maintenance-desc"
      @cancel.prevent
      @close="showMaintenanceDialog"
    >
      <h2 id="recovery-maintenance-title" class="recovery-maintenance-title">服务维护中，已暂停操作</h2>
      <p id="recovery-maintenance-desc" class="recovery-maintenance-text">
        草稿仍在本页，保存与刷新已暂停。维护结束后，请手动检查登录状态。系统不会自动重新提交，请先核对先前的操作结果。
      </p>
      <p v-if="maintenanceHold.status" class="recovery-maintenance-status" role="status">{{ maintenanceHold.status }}</p>
      <p v-if="maintenanceHold.confirm === 'check'" class="recovery-maintenance-confirm">
        如果登录已过期，检查后将返回登录页，未保存的输入会丢失。是否继续？
      </p>
      <p v-else-if="maintenanceHold.confirm === 'exit'" class="recovery-maintenance-confirm">
        确认退出本页？未保存的输入将丢失。若其他标签页已更换会话，不会清除新会话。
      </p>
      <div class="recovery-maintenance-actions">
        <template v-if="maintenanceHold.confirm === 'check'">
          <button type="button" @click="confirmMaintenanceCheck">确认检查</button>
          <button type="button" @click="maintenanceHold.confirm = null">取消</button>
        </template>
        <template v-else-if="maintenanceHold.confirm === 'exit'">
          <button type="button" @click="confirmMaintenanceExit">确认退出</button>
          <button type="button" @click="maintenanceHold.confirm = null">取消</button>
        </template>
        <template v-else>
          <button type="button" :disabled="!!maintenanceCheck" @click="maintenanceHold.confirm = 'check'">
            重新检查
          </button>
          <button type="button" @click="maintenanceHold.confirm = 'exit'">退出登录</button>
        </template>
      </div>
    </dialog>
  </template>

  <!-- 设置弹窗（全局可用） -->
  <el-dialog
    v-model="showSettings"
    title="设置"
    class="settings-dialog"
    width="min(560px, calc(100vw - 24px))"
    :close-on-click-modal="false"
  >
    <el-form label-width="100px" class="settings-form">
      <section class="settings-section" aria-labelledby="settings-account-title">
        <h3 id="settings-account-title" class="settings-section-title">账号</h3>
        <div class="settings-card">
          <div class="settings-row settings-current-user-row">
            <div class="settings-identity">
              <span class="settings-avatar" aria-hidden="true">{{ settingsUserInitial }}</span>
              <div class="settings-identity-copy">
                <span class="settings-caption">当前用户</span>
                <span class="settings-value">{{ currentUser.username || '未登录' }}</span>
              </div>
            </div>
            <div class="settings-account-actions">
              <el-button v-if="!isAdmin" @click="openSelfPasswordDialog">修改密码</el-button>
              <el-button text type="danger" @click="logout">退出登录</el-button>
            </div>
          </div>
        </div>
      </section>

      <section class="settings-section" aria-labelledby="settings-interface-title">
        <h3 id="settings-interface-title" class="settings-section-title">界面</h3>
        <div class="settings-card">
          <div v-if="!isAdmin" class="settings-row">
            <div class="settings-row-copy">
              <span class="settings-label">编辑模式</span>
              <p id="settings-edit-mode-help" class="settings-description">
                <span>基础：仅保留浏览与设计入口</span>
                <span>完全：显示全部编辑能力</span>
              </p>
            </div>
            <el-segmented
              v-model="editMode"
              :options="editModeOptions"
              class="settings-segmented"
              aria-label="编辑模式"
              aria-describedby="settings-edit-mode-help"
            />
          </div>
          <div class="settings-row">
            <span class="settings-label">主题</span>
            <el-segmented
              :model-value="isDark"
              :options="themeOptions"
              class="settings-segmented"
              aria-label="主题"
              @change="setTheme"
            >
              <template #default="{ item }">
                <span class="settings-theme-option">
                  <el-icon aria-hidden="true"><Moon v-if="item.value" /><Sunny v-else /></el-icon>
                  <span>{{ item.label }}</span>
                </span>
              </template>
            </el-segmented>
          </div>
        </div>
      </section>

      <section v-if="!isAdmin" class="settings-section" aria-labelledby="settings-data-title">
        <h3 id="settings-data-title" class="settings-section-title">项目与数据</h3>
        <div class="settings-card">
          <div class="settings-row settings-current-project-row">
            <div class="settings-identity">
              <span class="settings-project-icon" aria-hidden="true"
                ><el-icon><Folder /></el-icon
              ></span>
              <div class="settings-identity-copy">
                <span class="settings-caption">当前项目</span>
                <span class="settings-value">{{ selectedProject?.name || '请先选择项目' }}</span>
              </div>
            </div>
            <el-button data-test="agent-access-entry" :disabled="agentAccessProjectId === null" @click="openAgentAccess"
              >Agent 授权</el-button
            >
          </div>
          <div class="settings-row">
            <span class="settings-transfer-label"
              ><el-icon aria-hidden="true"><Upload /></el-icon>导出</span
            >
            <div class="settings-transfer-actions">
              <el-button aria-label="导出当前项目" :disabled="!selectedProject" @click="exportProjectDatabase"
                >当前项目</el-button
              >
              <el-button aria-label="导出所有项目" @click="exportFullDatabase">所有项目</el-button>
            </div>
          </div>
          <div class="settings-row">
            <span class="settings-transfer-label"
              ><el-icon aria-hidden="true"><Download /></el-icon>导入</span
            >
            <div class="settings-transfer-actions">
              <el-button aria-label="导入项目" :loading="importProjectLoading" @click="triggerImportProject"
                >项目文件</el-button
              >
              <el-button aria-label="导入 Word 文档" :disabled="!selectedProject" @click="openImportWordDialog"
                >Word 文档</el-button
              >
            </div>
          </div>
        </div>
      </section>

      <template v-if="isAdmin">
        <section class="settings-section" aria-labelledby="settings-global-title">
          <h3 id="settings-global-title" class="settings-section-title">全局设置</h3>
          <div class="settings-card settings-config-card">
            <el-form-item label="模板路径">
              <el-input v-model="settingsForm.template_path" placeholder="请输入模板 .db 文件的绝对路径" clearable />
            </el-form-item>
          </div>
        </section>
      </template>

      <input
        ref="importProjectInput"
        aria-label="导入项目数据库文件"
        type="file"
        accept=".db"
        style="display: none"
        @change="handleImportProject"
      />
    </el-form>
    <template v-if="isAdmin" #footer>
      <el-button
        @click="
          closeSelfPasswordDialog();
          showSettings = false;
        "
        >关闭</el-button
      >
      <el-button type="primary" @click="saveSettings">保存</el-button>
    </template>
  </el-dialog>

  <!-- Agent 授权（由设置中的当前项目入口打开；与设置弹窗并列而非嵌套） -->
  <AgentAccessDialog
    v-if="agentAccessMounted && agentAccessProjectId !== null"
    :model-value="showAgentAccess"
    :project-id="agentAccessProjectId"
    @update:model-value="showAgentAccess = $event"
  />

  <el-dialog
    v-model="showSelfPasswordDialog"
    title="修改密码"
    width="420px"
    append-to-body
    :close-on-click-modal="false"
    :before-close="closeSelfPasswordDialog"
  >
    <el-form label-width="100px">
      <el-form-item label="当前密码">
        <el-input
          v-model="selfPasswordForm.current_password"
          type="password"
          show-password
          autocomplete="current-password"
        />
      </el-form-item>
      <el-form-item label="新密码">
        <el-input v-model="selfPasswordForm.new_password" type="password" show-password autocomplete="new-password" />
      </el-form-item>
      <el-form-item label="确认新密码">
        <el-input
          v-model="selfPasswordForm.confirm_new_password"
          type="password"
          show-password
          autocomplete="new-password"
        />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button :disabled="selfPasswordSaving" @click="closeSelfPasswordDialog">取消</el-button>
      <el-button type="primary" :loading="selfPasswordSaving" @click="submitSelfPasswordChange">确认修改</el-button>
    </template>
  </el-dialog>
</template>

<style>
/* 根元素尺寸与滚动只作用于设置弹窗；不依赖无法命中传送根节点的 scoped 深层选择器。 */
.settings-dialog {
  display: flex;
  flex-direction: column;
  max-height: calc(100dvh - 48px);
  margin: 24px auto;
}

.settings-dialog .el-dialog__header,
.settings-dialog .el-dialog__footer {
  flex-shrink: 0;
}

.settings-dialog .el-dialog__body {
  min-height: 0;
  padding: 18px 8px 8px;
  overflow-y: auto;
}
</style>

<style scoped>
.auth-loading {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  min-height: 100vh;
  color: var(--color-text-secondary);
  background: var(--el-bg-color-page, #f5f7fa);
}

/* 身份校验保留屏：维护或被取代时只展示中立说明与键盘可达按钮，不打开任何受保护内容。 */
.recovery-hold {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 100vh;
  padding: 24px 16px;
  color: var(--color-text-primary);
  background: var(--color-bg-body);
  box-sizing: border-box;
}

.recovery-hold-card {
  width: min(440px, 100%);
  padding: 28px 24px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  background: var(--color-bg-card);
  box-shadow: var(--shadow-raised);
}

.recovery-hold-title {
  margin: 0 0 12px;
  font-size: var(--font-lg);
  line-height: var(--leading-tight);
  color: var(--color-text-primary);
}

.recovery-hold-text {
  margin: 0 0 20px;
  color: var(--color-text-secondary);
  line-height: var(--leading-normal);
  overflow-wrap: anywhere;
}

.recovery-hold-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
}

@media (max-width: 480px) {
  .recovery-hold-actions {
    flex-direction: column;
    align-items: stretch;
  }

  .recovery-hold-actions .el-button {
    margin-left: 0;
    width: 100%;
  }
}

.recovery-maintenance-dialog {
  margin: auto;
  width: min(520px, calc(100vw - 32px));
  padding: 24px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  background: var(--color-bg-card);
  color: var(--color-text-primary);
  box-shadow: var(--shadow-raised);
}

.recovery-maintenance-dialog::backdrop {
  background: rgba(0, 0, 0, 0.45);
}

.recovery-maintenance-title {
  margin: 0 0 12px;
  font-size: var(--font-lg);
  line-height: var(--leading-tight);
}

.recovery-maintenance-text,
.recovery-maintenance-status,
.recovery-maintenance-confirm {
  margin: 0 0 12px;
  color: var(--color-text-secondary);
  line-height: var(--leading-normal);
  overflow-wrap: anywhere;
}

.recovery-maintenance-status,
.recovery-maintenance-confirm {
  color: var(--color-text-primary);
}

.recovery-maintenance-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  margin-top: 16px;
}

.recovery-maintenance-actions button {
  padding: 6px 14px;
  border: 1px solid var(--color-border);
  border-radius: 4px;
  background: var(--color-bg-card);
  color: var(--color-text-primary);
  cursor: pointer;
}

.recovery-maintenance-actions button:first-child {
  background: var(--color-primary);
  color: var(--color-header-text);
}

.recovery-maintenance-actions button:disabled {
  opacity: 0.6;
  cursor: wait;
}

.recovery-maintenance-actions button:focus-visible {
  outline: 2px solid var(--el-color-primary, #409eff);
  outline-offset: 2px;
}

.project-item .drag-handle {
  flex-shrink: 0;
  padding: 4px;
  color: var(--color-text-muted);
  cursor: grab;
}

.project-select-btn {
  display: flex;
  align-items: center;
  flex: 1 1 auto;
  min-width: 0;
  padding: 0;
  border: 0;
  background: transparent;
  color: inherit;
  font: inherit;
  text-align: left;
  cursor: pointer;
}

.project-select-btn:focus-visible {
  outline: 2px solid rgba(255, 255, 255, 0.75);
  outline-offset: 2px;
}

.project-item-main {
  display: flex;
  align-items: center;
  gap: 8px;
  flex: 1 1 auto;
  min-width: 0;
  overflow: hidden;
}

.project-item-main .el-icon {
  flex-shrink: 0;
}

.project-item-name {
  display: block;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.project-action-btn {
  margin: 0;
  padding: 3px;
}

/* 侧边栏复制按钮三态对比度（仅作用于 .project-item .project-actions） */
.project-item .project-actions .project-action-btn--copy {
  color: rgba(255, 255, 255, 0.85);
}

.project-item:hover .project-actions .project-action-btn--copy {
  color: rgba(255, 255, 255, 0.75);
}

.project-item.active .project-actions .project-action-btn--copy {
  color: #ffffff;
}

.project-actions {
  display: flex;
  gap: 2px;
  align-items: center;
  flex-shrink: 0;
  margin-left: auto;
}

.settings-section + .settings-section {
  margin-top: 24px;
}

.settings-section-title {
  margin: 0 0 8px;
  color: var(--color-text-secondary);
  font-size: var(--font-sm);
  font-weight: 500;
  line-height: var(--leading-normal);
}

.settings-card {
  padding: 0 16px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  background: var(--color-bg-card);
}

.settings-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 12px 0;
}

.settings-row + .settings-row {
  border-top: 1px solid var(--color-border);
}

.settings-identity {
  display: flex;
  flex: 1 1 120px;
  align-items: center;
  gap: 12px;
  min-width: 0;
}

.settings-avatar,
.settings-project-icon {
  display: inline-flex;
  flex: 0 0 36px;
  align-items: center;
  justify-content: center;
  width: 36px;
  height: 36px;
}

.settings-avatar {
  border-radius: 50%;
  color: var(--color-header-text);
  background: var(--color-primary);
  font-size: var(--font-md);
  font-weight: 600;
}

.settings-project-icon {
  border-radius: var(--radius-sm);
  color: var(--color-text-secondary);
  background: var(--color-bg-hover);
  font-size: var(--font-lg);
}

.settings-identity-copy {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.settings-caption {
  color: var(--color-text-secondary);
  font-size: var(--font-sm);
}

.settings-value,
.settings-label {
  color: var(--color-text-primary);
  font-size: var(--font-base);
  line-height: var(--leading-normal);
  overflow-wrap: anywhere;
}

.settings-account-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 20px;
}

.settings-card :deep(.el-button) {
  min-height: 40px;
  margin-left: 0;
  border-radius: var(--radius-md);
}

.settings-row-copy {
  flex: 1 1 240px;
  min-width: 0;
}

.settings-description {
  display: flex;
  flex-wrap: wrap;
  gap: 0 10px;
  margin: 4px 0 0;
  color: var(--color-text-secondary);
  font-size: var(--font-sm);
  line-height: var(--leading-normal);
}

.settings-segmented {
  --el-segmented-color: var(--color-text-secondary);
  --el-segmented-bg-color: var(--color-bg-hover);
  --el-segmented-item-selected-color: var(--color-primary);
  --el-segmented-item-selected-bg-color: var(--color-bg-card);
  --el-segmented-item-hover-bg-color: var(--color-bg-subtle);
  --el-segmented-padding: 3px;
  --el-border-radius-base: 10px;
  flex-shrink: 0;
  min-height: 40px;
  margin-left: auto;
}

.settings-segmented :deep(.el-segmented__item) {
  box-sizing: border-box;
  min-width: 56px;
  padding: 0 12px;
}

.settings-segmented :deep(.el-segmented__item-selected) {
  box-shadow: var(--shadow-sm);
  border: 1px solid var(--color-border);
}

.settings-segmented :deep(.el-segmented__item-selected.is-focus-visible::before) {
  outline-color: var(--color-primary);
}

.settings-theme-option,
.settings-transfer-label {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.settings-transfer-label {
  color: var(--color-text-primary);
}

.settings-transfer-label .el-icon {
  color: var(--color-text-secondary);
  font-size: 16px;
}

.settings-transfer-actions {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
  width: 232px;
  max-width: 100%;
}

.settings-config-card {
  padding-block: 16px;
}

.settings-config-card :deep(.el-form-item:last-child) {
  margin-bottom: 0;
}

@media (max-width: 480px) {
  .settings-row-copy {
    flex-basis: 100%;
  }

  .settings-account-actions {
    margin-left: auto;
  }

  .settings-transfer-actions {
    width: 100%;
  }

  .settings-config-card :deep(.el-form-item) {
    flex-direction: column;
    align-items: stretch;
  }

  .settings-config-card :deep(.el-form-item__label) {
    justify-content: flex-start;
  }
}

.main-content-tabs {
  min-height: 0;
}

.admin-shell {
  width: 100%;
  max-width: 1200px;
  margin-inline: auto;
  padding-inline: 20px;
  box-sizing: border-box;
}

.admin-nav {
  margin-bottom: 12px;
}

.main-content-tabs :deep(.el-tabs__header) {
  margin-bottom: 0;
  padding-left: 20px;
}

.sidebar.collapsed {
  border-right: none;
}

.sidebar.collapsed .sidebar-content {
  display: none;
}

/* 弹窗圆角与头部渐变主题 */
:deep(.el-dialog) {
  border-radius: var(--radius-lg);
  overflow: hidden;
}

:deep(.el-dialog__header) {
  background: linear-gradient(135deg, var(--color-primary-subtle) 0%, var(--color-bg-card) 100%);
  padding-bottom: 12px;
  border-bottom: 1px solid var(--color-border);
}
</style>
