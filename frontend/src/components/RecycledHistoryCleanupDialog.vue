<script setup>
import { computed, onBeforeUnmount, ref, toRef, watch } from 'vue';
import { formatBytes } from '../composables/byteSize.js';
import { purgeBlockReasonLabel, useRecycledHistoryCleanup } from '../composables/useRecycledHistoryCleanup.js';

// C6 H3：回收站项目快速历史清理对话框。一次确认后按服务器给出的精确批次逐批清理；
// 停止、关闭、切换项目、会话变化或任何失败都会结束本轮，5xx/连接中断只提示结果未确认并只提供重新读取。
const DIALOG_WIDTH = 'min(720px, calc(100vw - 24px))';
const props = defineProps({
  modelValue: { type: Boolean, default: false },
  projectId: { type: Number, default: null },
  projectName: { type: String, default: '' },
});
const emit = defineEmits(['update:modelValue', 'changed']);

const {
  summary,
  loading,
  phase,
  error,
  outcome,
  checked,
  running,
  stopRequested,
  deletedCount,
  deletedBytes,
  cannotHelp,
  highestSeq,
  canStart,
  read,
  start,
  stop,
  close,
} = useRecycledHistoryCleanup(
  { visible: toRef(props, 'modelValue'), projectId: toRef(props, 'projectId') },
  { onChanged: () => emit('changed') },
);

const displayName = computed(
  () => props.projectName || summary.value?.project_name || (props.projectId !== null ? `#${props.projectId}` : ''),
);
const dialogTitle = computed(() => (displayName.value ? `清理快速历史：${displayName.value}` : '清理快速历史'));
const blockedLabel = computed(() => purgeBlockReasonLabel(summary.value?.purge_block_reason));

const cannotHelpText = computed(() => {
  const value = summary.value;
  if (!value) return '';
  return `恢复回执已有 ${value.receipts} 条，超过条数上限 ${value.limit_rows} 条，仅清理快速历史无法解决；该项目仍不能彻底删除。`;
});

const nothingLeftText = computed(() => {
  const value = summary.value;
  if (!value) return '';
  const pinned = value.pinned_count > 0 ? `（${value.pinned_count} 条正被恢复审阅占用）` : '';
  return `没有可清理的快速快照${pinned}，清理无法继续；项目仍不能彻底删除。`;
});

const batchText = computed(() => {
  const batch = summary.value?.batch;
  if (!batch || batch.count <= 0) return '';
  let range = '';
  if (Number.isSafeInteger(batch.first_capture_seq) && Number.isSafeInteger(batch.last_capture_seq)) {
    range =
      batch.first_capture_seq === batch.last_capture_seq
        ? `（序号 #${batch.first_capture_seq}）`
        : `（序号 #${batch.first_capture_seq}–#${batch.last_capture_seq}）`;
  }
  return (
    `下一批将清理 ${batch.count} 条快照${range}，约 ${formatBytes(batch.stored_bytes)}；` +
    `其中恢复前保护 ${batch.protection_count} 条、定时 ${batch.scheduled_count} 条。`
  );
});

const progressText = computed(() => {
  if (phase.value === 'loading') return '正在读取快速历史…';
  if (phase.value === 'running') {
    return `正在清理快速历史… 已清理 ${deletedCount.value} 条，约 ${formatBytes(deletedBytes.value)}。`;
  }
  if (phase.value === 'unconfirmed') return '清理结果未确认。';
  if (phase.value === 'error') return deletedCount.value > 0 ? `已清理 ${deletedCount.value} 条。` : '未执行清理。';
  if (phase.value === 'ready' && outcome.value) {
    if (outcome.value.kind === 'stopped') return '已停止清理。';
    if (outcome.value.kind === 'needs_reconfirm') return '已暂停，等待重新确认。';
    return '清理已结束。';
  }
  if (phase.value === 'ready' && canStart.value) return '等待确认。';
  return '';
});

const outcomeText = computed(() => {
  const kind = outcome.value?.kind;
  if (kind === 'under_limit') return '清理已完成：快速历史已在限制以内，可以彻底删除该项目。';
  if (kind === 'nothing_left') return nothingLeftText.value;
  if (kind === 'cannot_help') return '';
  if (kind === 'stopped') {
    return `已停止清理。本页已清理 ${deletedCount.value} 条，约 ${formatBytes(deletedBytes.value)}；项目仍在回收站，可核对后重新确认继续。`;
  }
  if (kind === 'needs_reconfirm') {
    return `下一批包含确认时未显示的新快照（序号 #${outcome.value.batchSeq} 高于确认时的最高序号 #${outcome.value.shownSeq}），已暂停；请核对后重新确认。`;
  }
  if (!summary.value) return '';
  if (!summary.value.purge_block_reason) return '快速历史已在限制以内，可以彻底删除该项目。';
  if (cannotHelp.value) return '';
  if (summary.value.batch.snapshot_ids.length === 0) return nothingLeftText.value;
  return '';
});

const outcomeType = computed(() => {
  if (outcome.value?.kind === 'under_limit') return 'success';
  if (outcome.value?.kind === 'stopped') return 'info';
  if (!outcome.value && summary.value && !summary.value.purge_block_reason) return 'success';
  return 'warning';
});

const confirmBox = ref(null);
let focusTimer = null;
function focusConfirm() {
  if (props.modelValue && phase.value === 'ready' && canStart.value) {
    confirmBox.value?.$el?.querySelector?.('input')?.focus?.();
  }
}
function scheduleFocus() {
  if (focusTimer !== null) clearTimeout(focusTimer);
  focusTimer = setTimeout(() => {
    focusTimer = null;
    focusConfirm();
  }, 0);
}
watch([phase, canStart, outcome], scheduleFocus, { flush: 'post' });
onBeforeUnmount(() => {
  if (focusTimer !== null) clearTimeout(focusTimer);
});

function requestClose() {
  close();
  emit('update:modelValue', false);
}

function handleBeforeClose() {
  requestClose();
}

function onModelValue(value) {
  if (!value) requestClose();
}
</script>

<template>
  <el-dialog
    :model-value="modelValue"
    :title="dialogTitle"
    :width="DIALOG_WIDTH"
    append-to-body
    class="recycled-history-cleanup-dialog"
    :close-on-click-modal="false"
    :before-close="handleBeforeClose"
    @update:model-value="onModelValue"
    @opened="focusConfirm"
  >
    <div class="cleanup-dialog" data-test="recycled-history-cleanup">
      <p class="cleanup-progress" role="status" aria-live="polite" data-test="cleanup-progress">{{ progressText }}</p>

      <template v-if="phase === 'error'">
        <el-alert :title="error" type="warning" :closable="false" show-icon data-test="cleanup-error" />
      </template>

      <section v-else-if="phase === 'unconfirmed'" class="cleanup-section" data-test="cleanup-unconfirmed">
        <h4>清理结果未确认</h4>
        <el-alert
          title="服务器没有返回可确认的结果，这一批可能已删除，也可能没有。页面不会自动重发；请重新读取快速历史确认当前状态，再决定是否继续。"
          type="warning"
          :closable="false"
          show-icon
        />
        <p v-if="deletedCount > 0" class="cleanup-note">
          此前已确认清理 {{ deletedCount }} 条，约 {{ formatBytes(deletedBytes) }}。
        </p>
      </section>

      <template v-else-if="summary">
        <section class="cleanup-section" data-test="cleanup-summary">
          <h4>项目快速历史</h4>
          <ul class="cleanup-facts" data-test="cleanup-facts">
            <li>项目：{{ displayName }}</li>
            <li>快照总数：{{ summary.snapshots }} 条</li>
            <li v-if="summary.protection_count !== null">其中恢复前保护：{{ summary.protection_count }} 条</li>
            <li>占用空间：{{ formatBytes(summary.stored_bytes) }}</li>
            <li>最高序号：{{ highestSeq === null ? '无记录' : `#${highestSeq}` }}</li>
            <li v-if="summary.pinned_count > 0">正被恢复审阅占用：{{ summary.pinned_count }} 条</li>
          </ul>
          <p class="cleanup-loss" data-test="cleanup-loss-note">
            清理会彻底删除该项目的快速历史快照（包括恢复前保护快照），删除后无法恢复。正式留档、Word
            原件和恢复回执都会保留；项目仍在回收站，彻底删除需要另行操作。
          </p>
        </section>

        <el-alert
          v-if="blockedLabel"
          :title="`彻底删除被阻止：${blockedLabel}`"
          type="warning"
          :closable="false"
          show-icon
          class="cleanup-message"
        />
        <el-alert
          v-if="cannotHelp"
          :title="cannotHelpText"
          type="warning"
          :closable="false"
          show-icon
          data-test="cleanup-cannot-help"
          class="cleanup-message"
        />
        <p v-if="batchText && !cannotHelp && summary.purge_block_reason" class="cleanup-note" data-test="cleanup-batch">
          {{ batchText }}
        </p>
        <el-alert
          v-if="outcomeText"
          :title="outcomeText"
          :type="outcomeType"
          :closable="false"
          show-icon
          data-test="cleanup-outcome"
          class="cleanup-message"
        />

        <div v-if="canStart && phase === 'ready'" class="cleanup-confirm" data-test="cleanup-confirm">
          <el-checkbox ref="confirmBox" v-model="checked" data-test="cleanup-confirm-checkbox" :disabled="running">
            我已了解：清理后快速历史无法恢复
          </el-checkbox>
        </div>
        <p v-if="deletedCount > 0" class="cleanup-note">
          本页已清理 {{ deletedCount }} 条，约 {{ formatBytes(deletedBytes) }}。
        </p>
      </template>
    </div>

    <template #footer>
      <template v-if="phase === 'error' || phase === 'unconfirmed'">
        <el-button type="primary" :loading="loading" data-test="cleanup-reread-button" @click="read"
          >重新读取</el-button
        >
      </template>
      <template v-else-if="phase === 'running'">
        <el-button data-test="cleanup-stop-button" :disabled="stopRequested" @click="stop">{{
          stopRequested ? '正在停止…' : '停止'
        }}</el-button>
      </template>
      <template v-else>
        <el-button @click="requestClose">关闭</el-button>
        <el-button
          v-if="canStart"
          type="danger"
          :disabled="!checked || running || loading"
          :loading="running"
          data-test="cleanup-confirm-button"
          @click="start"
        >
          确认清理并开始
        </el-button>
      </template>
    </template>
  </el-dialog>
</template>

<style scoped>
.cleanup-dialog {
  min-width: 0;
  color: var(--color-text-primary);
  line-height: 1.7;
  overflow-wrap: anywhere;
}
.cleanup-progress {
  min-height: 1.4em;
  margin: 0 0 8px;
  color: var(--color-text-secondary);
  font-size: 13px;
}
.cleanup-section {
  margin-block: 12px;
}
.cleanup-section h4 {
  margin: 0 0 8px;
  font-size: 15px;
}
.cleanup-facts {
  margin: 0;
  padding-left: 20px;
  line-height: 1.8;
}
.cleanup-loss,
.cleanup-note {
  color: var(--color-text-secondary);
  line-height: 1.6;
}
.cleanup-loss {
  margin-top: 8px;
}
.cleanup-message {
  margin-block: 12px;
}
.cleanup-confirm {
  margin-top: 12px;
}
@media (max-width: 600px) {
  .cleanup-dialog {
    font-size: 13px;
  }
}
</style>
