<script setup>
import { computed, toRef } from 'vue';
import QuickHistorySafety from './QuickHistorySafety.vue';
import { QUICK_STATUS_PAGE_SIZE, useQuickHistoryStatus } from '../composables/useQuickHistoryControls.js';
import {
  QUICK_CLEANUP_LABELS,
  QUICK_LIFECYCLE_LABELS,
  QUICK_ROUND_LABELS,
  codeLabel,
  describeCleanupReason,
  describeOrigin,
  describePolicy,
  describeProjectCapture,
  formatDecimalMegabytes,
  readPolicyInteger,
} from '../composables/quickHistoryLabels.js';

const props = defineProps({
  active: { type: Boolean, default: true },
});
const emit = defineEmits(['access-lost']);
const {
  expanded,
  status,
  page,
  loading,
  error,
  editing,
  form,
  draft,
  saving,
  saveError,
  saveUnknown,
  serverPolicy,
  serverPolicyError,
  rereading,
  summaryUnconfirmed,
  saveBlocked,
  toggle,
  load,
  openEditor,
  closeEditor,
  savePolicy,
  rereadPolicy,
} = useQuickHistoryStatus(toRef(props, 'active'), () => emit('access-lost'));
// C6 S4c-2b：宿主在恢复完成后调用；只在卡片展开且页面活动时重读当前页（load 自身判断）。
defineExpose({ refreshIfOpen: () => load(page.value) });

const liveText = computed(() =>
  status.value?.automatic_capture_available
    ? '自动快照任务：在本服务进程中运行（约每 300 秒检查一轮）'
    : '自动快照任务：未在本服务进程中运行；未运行时不会自动生成或清理快速记录',
);
const roundText = computed(() => {
  const round = status.value?.round;
  if (!round?.recorded) return '最近一轮：尚无轮次记录';
  const time = round.checked_at ? ` · ${round.checked_at}（UTC）` : ' · 无时间记录';
  return `最近一轮：${codeLabel(QUICK_ROUND_LABELS, round.status)}${time}`;
});
const sizeHint = computed(() => {
  const bytes = readPolicyInteger(form.value?.sizeBytes);
  return bytes.value === null ? '' : `= ${formatDecimalMegabytes(bytes.value)}（十进制，1 MB = 1,000,000 字节）`;
});
const summaryNote = computed(() =>
  saveUnknown.value
    ? '此前的保存结果未确认，此摘要可能早于该保存；请核对下方服务器当前读取到的策略，或点击「刷新状态」。'
    : '此前的保存结果未在本页确认，此摘要可能早于该保存；请点击「刷新状态」核对，刷新成功前不能编辑或保存策略。',
);
</script>

<template>
  <section class="quick-status" aria-labelledby="quick-status-title">
    <div class="quick-status-header">
      <h3 id="quick-status-title">自动快照状态（全局）</h3>
      <el-button :aria-expanded="expanded ? 'true' : 'false'" aria-controls="quick-status-body" @click="toggle">{{
        expanded ? '收起自动快照状态' : '展开自动快照状态'
      }}</el-button>
    </div>
    <p class="quick-note">所有项目共用一项保留策略；展开后才读取服务器当前状态。</p>
    <div v-if="expanded" id="quick-status-body" v-loading="loading" class="quick-status-body">
      <el-alert v-if="error" type="warning" :title="error" :closable="false" class="quick-message" />
      <QuickHistorySafety :active="active" @access-lost="emit('access-lost')" />
      <template v-if="status">
        <ul class="quick-facts">
          <li>{{ liveText }}</li>
          <li>{{ roundText }}</li>
        </ul>
        <p class="quick-note">
          轮次记录只说明后台写入过结果，时间可能早于本次服务启动，也不代表每个项目都成功；请逐项查看下表。
        </p>
        <section class="quick-policy-summary" aria-labelledby="quick-policy-title">
          <h4 id="quick-policy-title">保留策略（所有项目共用）</h4>
          <p v-for="line in describePolicy(status.policy)" :key="line">{{ line }}</p>
          <p v-if="summaryUnconfirmed" class="quick-unknown" role="status">{{ summaryNote }}</p>
          <p class="quick-note">
            运行中的自动任务从下一轮开始应用已保存的策略；任务未运行时不会清理。每个项目最新一条已校验的定时快照、恢复前保护快照和进行中审阅的快照不会被自动清理。
          </p>
          <el-button v-if="!editing" :disabled="summaryUnconfirmed" @click="openEditor">编辑策略</el-button>
        </section>
        <section v-if="editing && form" class="quick-policy-editor" aria-labelledby="quick-policy-editor-title">
          <h4 id="quick-policy-editor-title">编辑保留策略</h4>
          <p class="quick-note">
            保存后立即写入服务器配置，检查间隔固定为 300
            秒，不可修改。运行中的自动任务从下一轮开始按新策略检查和清理；多个管理员同时保存时以最后一次保存为准。被自动清理的定时快照无法找回。
          </p>
          <el-form label-position="top" :disabled="saving" @submit.prevent>
            <el-form-item label="按天数清理">
              <el-switch v-model="form.ageEnabled" aria-label="按天数清理" />
            </el-form-item>
            <el-form-item label="保留天数">
              <el-input v-model="form.ageDays" inputmode="numeric" data-test="quick-age-days" aria-label="保留天数" />
            </el-form-item>
            <el-form-item label="按容量清理">
              <el-switch v-model="form.sizeEnabled" aria-label="按容量清理" />
            </el-form-item>
            <el-form-item label="每个项目的定时快照存储上限（字节，按存储大小计，不含展开大小）">
              <el-input
                v-model="form.sizeBytes"
                inputmode="numeric"
                data-test="quick-size-bytes"
                aria-label="每个项目的定时快照存储上限（字节）"
              />
              <p v-if="sizeHint" class="quick-note quick-size-hint">{{ sizeHint }}</p>
            </el-form-item>
          </el-form>
          <ul v-if="draft.errors.length" class="quick-errors" role="alert">
            <li v-for="message in draft.errors" :key="message">{{ message }}</li>
          </ul>
          <p v-if="saveError" class="quick-errors" role="alert">{{ saveError }}</p>
          <template v-if="saveUnknown">
            <p class="quick-unknown" role="status">
              此前的保存结果未确认：服务器没有给出可确认的结果，策略可能已保存，也可能未保存。页面不会自动重发；请核对下方服务器当前读取到的策略，确需修改时再显式保存。
            </p>
            <section class="quick-server-policy" aria-label="服务器当前读取到的策略">
              <h5>服务器当前读取到的策略</h5>
              <p v-if="serverPolicyError">{{ serverPolicyError }}</p>
              <template v-else-if="serverPolicy">
                <p v-for="line in describePolicy(serverPolicy)" :key="line">{{ line }}</p>
              </template>
              <p v-else>读取中…</p>
              <el-button :disabled="rereading || saving" @click="rereadPolicy">重新读取服务器策略</el-button>
            </section>
          </template>
          <div class="quick-actions">
            <el-button :disabled="saving" @click="closeEditor">取消编辑</el-button>
            <el-button type="primary" :disabled="saveBlocked" :loading="saving" @click="savePolicy">保存策略</el-button>
          </div>
        </section>
        <el-table :data="status.items" class="quick-status-table" empty-text="暂无项目的快速记录状态">
          <el-table-column label="项目" min-width="170">
            <template #default="{ row }">
              <div>{{ row.project_name }}（#{{ row.project_id }}）</div>
              <div class="quick-subtle">{{ codeLabel(QUICK_LIFECYCLE_LABELS, row.lifecycle) }}</div>
            </template>
          </el-table-column>
          <el-table-column label="最近采集" min-width="250">
            <template #default="{ row }">
              <div class="quick-capture">{{ describeProjectCapture(row) }}</div>
              <div class="quick-subtle">核对时间：{{ row.checked_at || '无记录' }}</div>
              <div class="quick-subtle">最近生成：{{ row.last_captured_at || '无记录' }}</div>
              <div class="quick-subtle">最高序号：{{ row.last_capture_seq ?? '无记录' }}</div>
            </template>
          </el-table-column>
          <el-table-column label="最近清理" min-width="200">
            <template #default="{ row }">
              <div class="quick-cleanup">{{ codeLabel(QUICK_CLEANUP_LABELS, row.cleanup_status) }}</div>
              <div v-if="row.cleanup_reason" class="quick-subtle">
                原因：{{ describeCleanupReason(row.cleanup_reason) }}
              </div>
            </template>
          </el-table-column>
          <el-table-column label="快照统计" min-width="340">
            <template #default="{ row }">
              <div>定时：{{ describeOrigin(row.origins.scheduled) }}</div>
              <div>恢复前保护：{{ describeOrigin(row.origins.restore_protection) }}</div>
            </template>
          </el-table-column>
          <el-table-column label="进行中审阅" min-width="150">
            <template #default="{ row }">{{ row.active_pins }} 个进行中的恢复审阅</template>
          </el-table-column>
        </el-table>
        <el-pagination
          v-if="status.total > QUICK_STATUS_PAGE_SIZE"
          :current-page="page"
          :page-size="QUICK_STATUS_PAGE_SIZE"
          :total="status.total"
          :disabled="saving"
          layout="prev, pager, next, total"
          @current-change="load"
        />
      </template>
      <div class="quick-actions">
        <el-button :disabled="loading || saving" @click="load(page)">刷新状态</el-button>
      </div>
    </div>
  </section>
</template>

<style scoped>
.quick-status {
  margin-block: 16px;
  padding: 16px;
  border: 1px solid var(--color-border);
  border-radius: 8px;
  background: var(--color-bg-card);
}
.quick-status-header {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
}
.quick-status-header h3 {
  margin: 0 auto 0 0;
  font-size: 16px;
}
.quick-status h4,
.quick-status h5 {
  margin-block: 12px 6px;
}
.quick-note,
.quick-subtle {
  color: var(--color-text-secondary);
  line-height: 1.6;
}
.quick-subtle {
  font-size: 12px;
}
.quick-facts {
  margin-block: 12px;
  padding-left: 20px;
  line-height: 1.8;
}
.quick-message {
  margin-block: 12px;
}
.quick-policy-editor,
.quick-server-policy {
  margin-block: 12px;
  padding: 12px;
  border: 1px solid var(--color-border);
  border-radius: 4px;
}
.quick-errors,
.quick-unknown {
  color: var(--color-danger);
  line-height: 1.6;
}
.quick-size-hint {
  margin: 4px 0 0;
}
.quick-actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 12px;
}
.quick-actions .el-button {
  margin-left: 0;
}
.quick-status-table {
  width: 100%;
  margin-top: 12px;
}
.quick-status-body {
  overflow-wrap: anywhere;
}
@media (max-width: 600px) {
  .quick-status {
    padding: 12px;
  }
}
</style>
