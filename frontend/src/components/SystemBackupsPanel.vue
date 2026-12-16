<script setup>
import { computed, toRef } from 'vue';
import {
  SYSTEM_BACKUP_DOWNLOAD_CAP,
  SYSTEM_BACKUP_PAGE_SIZE,
  RUN_ORIGIN_LABELS,
  RUN_STATUS_LABELS,
  useSystemBackups,
} from '../composables/useSystemBackups.js';
import { formatQuotaBytes, formatExactBytes } from '../composables/quickHistoryLabels.js';

const props = defineProps({
  active: { type: Boolean, default: true },
});
const emit = defineEmits(['access-lost']);
const {
  expanded,
  status,
  policy,
  loading,
  error,
  sets,
  setsTotal,
  setsPage,
  selectedSet,
  selectionLoading,
  isRowTargetReady,
  projects,
  projectsTotal,
  projectsPage,
  selectedProject,
  records,
  recordsTotal,
  recordsPage,
  selectedRecord,
  beforeId,
  afterId,
  comparison,
  comparisonLoading,
  canCompare,
  manualRequestId,
  manualRunId,
  manualStatus,
  manualUnknown,
  manualBusy,
  editorOpen,
  policyForm,
  policyPreview,
  policySaving,
  cleanupPreview,
  cleanupBusy,
  toggle,
  loadStatus,
  requestManualBackup,
  lookupRequest,
  loadSets,
  openSet,
  loadSetProjects,
  openProject,
  loadRecords,
  openRecord,
  downloadOriginal,
  compare,
  downloadReport,
  downloadFullSet,
  openPolicyEditor,
  closePolicyEditor,
  previewPolicy,
  savePolicy,
  previewCleanup,
  confirmCleanup,
  deleteSet,
} = useSystemBackups(toRef(props, 'active'), () => emit('access-lost'));

const statusLabel = (code) => RUN_STATUS_LABELS[code] || '未知状态';
const originLabel = (code) => RUN_ORIGIN_LABELS[code] || '未知来源';
const downloadCapText = formatQuotaBytes(SYSTEM_BACKUP_DOWNLOAD_CAP);

// 未知/null 与实测 0 分开：只有明确为整数时才显示字节数，否则显示“未知/不适用”。
function storageText(value) {
  if (value === null || value === undefined) return '未知（服务器未提供）';
  return formatExactBytes(value);
}
const residualUnknown = computed(() =>
  Boolean(status.value?.warnings?.some((item) => item.code === 'SYSTEM_BACKUP_RESIDUAL_UNKNOWN')),
);
const storageRows = computed(() => {
  const storage = status.value?.storage;
  if (!storage) return [];
  const residualText = residualUnknown.value
    ? `${formatExactBytes(storage.residual_bytes)}（已知下限，存在无法完整测量的残留）`
    : formatExactBytes(storage.residual_bytes);
  return [
    ['保留完整备份', formatExactBytes(storage.retained_bytes)],
    ['手动备份', formatExactBytes(storage.manual_bytes)],
    ['保护中', formatExactBytes(storage.protection_bytes)],
    ['暂存（采集/发布）', `${formatExactBytes(storage.staging_bytes)} / ${formatExactBytes(storage.transport_bytes)}`],
    ['残留（未回收）', residualText],
    ['可用空间', storageText(storage.free_bytes)],
    ['C6 预留', storageText(storage.c6_reserve_bytes)],
    ['同盘', storage.same_device === null ? '未知' : storage.same_device ? '是' : '否'],
  ];
});
const nextDueText = computed(() => {
  const due = status.value?.next_due;
  if (!due) return '无（定时未启用或无到期点）';
  return `${due.local_date} ${due.time}（${due.zone}，偏移 ${due.offset_minutes} 分钟）`;
});
const runErrorText = (run) => (run.error ? ` · 错误：${run.error.code}：${run.error.detail}` : '');
const lastOutcomeText = computed(() => {
  const last = status.value?.last_outcome;
  if (!last) return '尚无运行结果';
  const origin = originLabel(last.origin);
  const when = last.completed_at || last.created_at;
  return `${origin} · ${statusLabel(last.status)} · ${when}${runErrorText(last)}`;
});
const activeRunText = computed(() => {
  const activeRun = status.value?.active_run;
  if (!activeRun) return '无进行中的运行';
  const total = activeRun.progress.projects_total;
  const done = activeRun.progress.projects_done;
  const progress = total === null ? `${done} 个项目已处理（总数未知）` : `${done}/${total} 个项目`;
  return `${originLabel(activeRun.origin)} · ${statusLabel(activeRun.status)} · ${progress}${runErrorText(activeRun)}`;
});
const rowHintId = (setId) => `system-backups-row-hint-${setId}`;
const manualStateText = computed(() => {
  if (manualUnknown.value) return '结果未确认；页面不会自动重试，请按请求编号查询';
  if (manualStatus.value) return statusLabel(manualStatus.value);
  return '未发起';
});
const downloadUnavailable = computed(
  () => !(typeof window !== 'undefined' && typeof window.showSaveFilePicker === 'function'),
);
</script>

<template>
  <section class="system-backups" aria-labelledby="system-backups-title">
    <div class="system-backups-header">
      <h3 id="system-backups-title">系统完整备份（全局）</h3>
      <el-button :aria-expanded="expanded ? 'true' : 'false'" aria-controls="system-backups-body" @click="toggle">{{
        expanded ? '收起系统完整备份' : '展开全局备份状态'
      }}</el-button>
    </div>
    <p class="system-backups-note">
      这是与应用“备份与留档”页中项目级留档独立的全局完整备份：保存全部用户、权限、项目与受管文件，可跨项目浏览。所有操作仅限当前管理员。
    </p>
    <div v-if="expanded" id="system-backups-body" v-loading="loading" class="system-backups-body">
      <el-alert v-if="error" type="warning" :title="error" :closable="false" class="system-backups-message" />
      <template v-if="status">
        <ul class="system-backups-facts" aria-live="polite">
          <li>服务可用：{{ status.available ? '是' : '否' }}</li>
          <li>状态：{{ status.busy ? '正忙' : '空闲' }}</li>
          <li>进行中：{{ activeRunText }}</li>
          <li>下次定时：{{ nextDueText }}</li>
          <li>观察到时区：{{ status.observed_zone }}（偏移 {{ status.offset_minutes }} 分钟）</li>
          <li v-if="status.clock_warning" class="system-backups-warn">时钟告警：{{ status.clock_warning }}</li>
          <li>最近结果：{{ lastOutcomeText }}</li>
        </ul>
        <el-button :disabled="loading" :loading="loading" @click="loadStatus">刷新状态</el-button>
        <ul v-if="status.warnings.length" class="system-backups-warn" role="status">
          <li v-for="(warning, index) in status.warnings" :key="index">{{ warning.code }}：{{ warning.detail }}</li>
        </ul>
        <section class="system-backups-storage" aria-labelledby="system-backups-storage-title">
          <h4 id="system-backups-storage-title">存储占用（未知与实测 0 分开显示）</h4>
          <dl class="system-backups-storage-list">
            <template v-for="[label, value] in storageRows" :key="label">
              <dt>{{ label }}</dt>
              <dd>{{ value }}</dd>
            </template>
          </dl>
        </section>
      </template>

      <section class="system-backups-manual" aria-labelledby="system-backups-manual-title">
        <h4 id="system-backups-manual-title">立即完整备份（手动）</h4>
        <p class="system-backups-note">
          手动备份为所有活动项目生成一次完整备份与双份原件，期间短暂保护受管文件删除；手动备份不会自动清理。
        </p>
        <el-button
          type="primary"
          :disabled="manualBusy || status?.busy"
          :loading="manualBusy"
          @click="requestManualBackup"
          >请求立即完整备份</el-button
        >
        <div class="system-backups-manual-state" aria-live="polite">
          <p>
            请求编号：<code>{{ manualRequestId || '无' }}</code>
          </p>
          <p>
            运行编号：<code>{{ manualRunId || '无' }}</code>
          </p>
          <p>状态：{{ manualStateText }}</p>
          <el-button v-if="manualRequestId" :disabled="manualBusy" @click="lookupRequest">查询请求结果</el-button>
        </div>
      </section>

      <section class="system-backups-policy" aria-labelledby="system-backups-policy-title">
        <h4 id="system-backups-policy-title">定时备份与保留策略</h4>
        <template v-if="policy">
          <p>
            每日 {{ policy.policy.schedule.time }}（{{
              policy.policy.schedule.enabled ? '已启用' : '已停用'
            }}）；按天数保留 {{ policy.policy.age.days }} 天（{{
              policy.policy.age.enabled ? '已启用' : '已停用'
            }}）；按容量保留
            {{ policy.policy.size.bytes === null ? '未设置' : formatQuotaBytes(policy.policy.size.bytes) }}（{{
              policy.policy.size.enabled ? '已启用' : '已停用'
            }}）；版本 {{ policy.generation }}。
          </p>
          <el-button v-if="!editorOpen" @click="openPolicyEditor">编辑策略</el-button>
        </template>
        <p v-else>策略读取中或不可用。</p>
        <section v-if="editorOpen && policyForm" class="system-backups-policy-editor" aria-label="编辑完整备份策略">
          <el-form label-position="top" :disabled="policySaving" @submit.prevent>
            <el-form-item label="启用每日定时">
              <el-switch v-model="policyForm.scheduleEnabled" aria-label="启用每日定时" />
            </el-form-item>
            <el-form-item label="每日执行时间（HH:MM）">
              <el-input v-model="policyForm.scheduleTime" data-test="backup-schedule-time" aria-label="每日执行时间" />
            </el-form-item>
            <el-form-item label="按天数清理">
              <el-switch v-model="policyForm.ageEnabled" aria-label="按天数清理" />
            </el-form-item>
            <el-form-item label="保留天数">
              <el-input
                v-model="policyForm.ageDays"
                inputmode="numeric"
                data-test="backup-age-days"
                aria-label="保留天数"
              />
            </el-form-item>
            <el-form-item label="按容量清理">
              <el-switch v-model="policyForm.sizeEnabled" aria-label="按容量清理" />
            </el-form-item>
            <el-form-item label="容量上限（字节）">
              <el-input
                v-model="policyForm.sizeBytes"
                inputmode="numeric"
                data-test="backup-size-bytes"
                aria-label="容量上限（字节）"
              />
            </el-form-item>
          </el-form>
          <div v-if="policyPreview" class="system-backups-preview" role="status">
            <p>
              预览：可清理 {{ policyPreview.cleanup.eligible }} 组，受保护
              {{ policyPreview.cleanup.protected }} 组，可清理
              {{ formatExactBytes(policyPreview.cleanup.eligible_bytes) }}；预计保留
              {{ formatExactBytes(policyPreview.cleanup.projected_retained_bytes) }}。
            </p>
            <ul v-if="policyPreview.cleanup.warnings.length" class="system-backups-warn">
              <li v-for="(warning, index) in policyPreview.cleanup.warnings" :key="index">
                {{ warning.code }}：{{ warning.detail }}
              </li>
            </ul>
          </div>
          <div class="system-backups-actions">
            <el-button :disabled="policySaving" @click="closePolicyEditor">取消</el-button>
            <el-button :disabled="policySaving" @click="previewPolicy">预览影响</el-button>
            <el-button
              type="primary"
              :disabled="policySaving || !policyPreview"
              :loading="policySaving"
              @click="savePolicy"
              >保存策略</el-button
            >
          </div>
        </section>
      </section>

      <section class="system-backups-cleanup" aria-labelledby="system-backups-cleanup-title">
        <h4 id="system-backups-cleanup-title">定时清理</h4>
        <el-button :disabled="cleanupBusy" :loading="cleanupBusy" @click="previewCleanup">预览定时清理</el-button>
        <div v-if="cleanupPreview" class="system-backups-preview" role="status">
          <p>
            可清理 {{ cleanupPreview.eligible.length }} 组，受保护 {{ cleanupPreview.protected.length }} 组；可回收
            {{ formatExactBytes(cleanupPreview.eligible_bytes) }}，预计保留
            {{ formatExactBytes(cleanupPreview.projected_retained_bytes) }}。
          </p>
          <ul v-if="cleanupPreview.warnings.length" class="system-backups-warn">
            <li v-for="(warning, index) in cleanupPreview.warnings" :key="index">
              {{ warning.code }}：{{ warning.detail }}
            </li>
          </ul>
          <el-button type="danger" :disabled="cleanupBusy" @click="confirmCleanup">执行定时清理</el-button>
        </div>
      </section>

      <section class="system-backups-catalog" aria-labelledby="system-backups-catalog-title">
        <h4 id="system-backups-catalog-title">已封存完整备份集合</h4>
        <el-button @click="loadSets(1)">加载备份集合</el-button>
        <el-table :data="sets" empty-text="暂无完整备份集合" class="system-backups-table">
          <el-table-column label="捕获时间" min-width="200">
            <template #default="{ row }">{{ row.captured_at }}</template>
          </el-table-column>
          <el-table-column label="来源" min-width="80">
            <template #default="{ row }">{{ originLabel(row.origin) }}</template>
          </el-table-column>
          <el-table-column label="状态" min-width="160">
            <template #default="{ row }">
              <span>{{ row.usable ? '可用于恢复' : '不可用' }}</span>
              <span v-if="row.protected_reasons.length"> · 受保护：{{ row.protected_reasons.join('、') }}</span>
            </template>
          </el-table-column>
          <el-table-column label="大小" min-width="120">
            <template #default="{ row }">{{ formatExactBytes(row.byte_count) }}</template>
          </el-table-column>
          <el-table-column label="项目" min-width="120">
            <template #default="{ row }">{{ row.active_project_count }}/{{ row.project_count }} 活动</template>
          </el-table-column>
          <el-table-column label="操作" min-width="320">
            <template #default="{ row }">
              <el-button
                link
                type="primary"
                :aria-pressed="isRowTargetReady(row.id) ? 'true' : 'false'"
                :aria-describedby="isRowTargetReady(row.id) ? undefined : rowHintId(row.id)"
                @click="openSet(row.id)"
                >选择集合</el-button
              >
              <el-button
                link
                type="primary"
                :disabled="!isRowTargetReady(row.id)"
                :aria-describedby="isRowTargetReady(row.id) ? undefined : rowHintId(row.id)"
                @click="loadSetProjects(1, row.id)"
                >查看项目</el-button
              >
              <el-button
                link
                type="primary"
                :disabled="!isRowTargetReady(row.id)"
                :aria-describedby="isRowTargetReady(row.id) ? undefined : rowHintId(row.id)"
                @click="downloadFullSet(row.id)"
                >下载完整备份</el-button
              >
              <el-button link type="danger" :disabled="cleanupBusy" @click="deleteSet(row.id)">删除集合</el-button>
              <p v-if="!isRowTargetReady(row.id)" :id="rowHintId(row.id)" class="system-backups-row-hint">
                {{
                  selectionLoading
                    ? '正在读取所选集合详情，请稍候后再查看项目或下载。'
                    : '请先点击“选择集合”加载该集合，再查看项目或下载完整备份。'
                }}
              </p>
            </template>
          </el-table-column>
        </el-table>
        <el-pagination
          v-if="setsTotal > SYSTEM_BACKUP_PAGE_SIZE"
          :current-page="setsPage"
          :page-size="SYSTEM_BACKUP_PAGE_SIZE"
          :total="setsTotal"
          layout="prev, pager, next, total"
          @current-change="loadSets"
        />
        <p v-if="downloadUnavailable" class="system-backups-warn" role="status">
          当前浏览器不支持分块保存完整备份（需要用户可写文件流）；不会回退到内存缓存下载。
        </p>
        <p class="system-backups-note">完整备份上限 {{ downloadCapText }}；超出会被拒绝而不是截断。</p>
      </section>

      <section v-if="selectedSet" class="system-backups-projects" aria-labelledby="system-backups-projects-title">
        <h4 id="system-backups-projects-title">集合内项目</h4>
        <el-table :data="projects" empty-text="读取项目或该集合无项目" class="system-backups-table">
          <el-table-column label="项目" min-width="180">
            <template #default="{ row }">{{ row.name }}（#{{ row.project_id }}）</template>
          </el-table-column>
          <el-table-column label="已删除" min-width="80">
            <template #default="{ row }">{{ row.deleted ? '是（回收站）' : '否' }}</template>
          </el-table-column>
          <el-table-column label="记录数" min-width="80">
            <template #default="{ row }">{{ row.records_count }}</template>
          </el-table-column>
          <el-table-column label="操作" min-width="120">
            <template #default="{ row }">
              <el-button link type="primary" @click="openProject(row)">查看记录</el-button>
            </template>
          </el-table-column>
        </el-table>
        <el-pagination
          v-if="projectsTotal > SYSTEM_BACKUP_PAGE_SIZE"
          :current-page="projectsPage"
          :page-size="SYSTEM_BACKUP_PAGE_SIZE"
          :total="projectsTotal"
          layout="prev, pager, next, total"
          @current-change="loadSetProjects"
        />
      </section>

      <section v-if="selectedProject" class="system-backups-records" aria-labelledby="system-backups-records-title">
        <h4 id="system-backups-records-title">集合内记录</h4>
        <el-table :data="records" empty-text="该集合项目无可浏览记录" class="system-backups-table">
          <el-table-column prop="label" label="记录标签" min-width="160" />
          <el-table-column prop="created_at" label="创建时间" min-width="200" />
          <el-table-column label="操作" min-width="280">
            <template #default="{ row }">
              <el-button link type="primary" @click="openRecord(row)">查看设计</el-button>
              <el-button link type="primary" @click="downloadOriginal(row, 'ecrf')">下载 eCRF</el-button>
              <el-button link type="primary" @click="downloadOriginal(row, 'acrf')">下载 aCRF</el-button>
            </template>
          </el-table-column>
        </el-table>
        <el-pagination
          v-if="recordsTotal > SYSTEM_BACKUP_PAGE_SIZE"
          :current-page="recordsPage"
          :page-size="SYSTEM_BACKUP_PAGE_SIZE"
          :total="recordsTotal"
          layout="prev, pager, next, total"
          @current-change="loadRecords"
        />
        <section v-if="selectedRecord" class="system-backups-detail" aria-label="所选记录详情">
          <h5>{{ selectedRecord.record.label }}</h5>
          <p class="system-backups-note">
            设计校验值：<code>{{ selectedRecord.record.content_hash }}</code>
          </p>
          <p>创建时间：{{ selectedRecord.record.created_at }}（UTC 展示，服务器按需附时区）</p>
        </section>
        <section class="system-backups-compare" aria-labelledby="system-backups-compare-title">
          <h5 id="system-backups-compare-title">集合内比较</h5>
          <el-form label-position="top">
            <el-form-item label="比较前记录 ID">
              <el-input v-model="beforeId" aria-label="比较前记录 ID" />
            </el-form-item>
            <el-form-item label="比较后记录 ID">
              <el-input v-model="afterId" aria-label="比较后记录 ID" />
            </el-form-item>
          </el-form>
          <div class="system-backups-actions">
            <el-button :disabled="!canCompare || comparisonLoading" :loading="comparisonLoading" @click="compare()"
              >比较</el-button
            >
            <el-button :disabled="!comparison" @click="downloadReport">下载修订摘要</el-button>
          </div>
          <p v-if="comparison" class="system-backups-note">
            比较结果校验值：<code>{{ comparison.result_hash }}</code>
          </p>
        </section>
      </section>
    </div>
  </section>
</template>

<style scoped>
.system-backups {
  margin-block: 16px;
  padding: 16px;
  border: 1px solid var(--color-border);
  border-radius: 8px;
  background: var(--color-bg-card);
  overflow-wrap: anywhere;
}
.system-backups-header {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
}
.system-backups-header h3 {
  margin: 0 auto 0 0;
  font-size: 16px;
}
.system-backups h4,
.system-backups h5 {
  margin-block: 12px 6px;
}
.system-backups-note {
  color: var(--color-text-secondary);
  line-height: 1.6;
}
.system-backups-message {
  margin-block: 12px;
}
.system-backups-facts {
  margin-block: 12px;
  padding-left: 20px;
  line-height: 1.8;
}
.system-backups-warn {
  color: var(--color-danger);
  line-height: 1.6;
}
.system-backups-storage-list {
  display: grid;
  grid-template-columns: max-content 1fr;
  gap: 4px 12px;
  margin: 8px 0;
}
.system-backups-storage-list dt {
  color: var(--color-text-secondary);
}
.system-backups-storage-list dd {
  margin: 0;
}
.system-backups-manual,
.system-backups-policy,
.system-backups-cleanup,
.system-backups-catalog,
.system-backups-projects,
.system-backups-records {
  margin-block: 16px;
  padding: 12px;
  border: 1px solid var(--color-border);
  border-radius: 4px;
}
.system-backups-manual-state {
  margin-block: 12px;
  overflow-wrap: anywhere;
}
.system-backups-policy-editor,
.system-backups-preview {
  margin-block: 12px;
}
.system-backups-actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 12px;
}
.system-backups-actions .el-button {
  margin-left: 0;
}
.system-backups-table {
  width: 100%;
  margin-top: 12px;
}
.system-backups-row-hint {
  margin: 4px 0 0;
  color: var(--color-text-secondary);
  font-size: 12px;
  line-height: 1.4;
}
.system-backups-compare {
  margin-top: 16px;
}
@media (max-width: 600px) {
  .system-backups {
    padding: 12px;
  }
}
</style>
