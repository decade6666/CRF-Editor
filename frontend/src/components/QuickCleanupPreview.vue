<script setup>
import { computed, toRef } from 'vue';
import { useQuickCleanupPreview } from '../composables/useQuickHistoryControls.js';
import {
  QUICK_CLEANUP_LABELS,
  QUICK_CLEANUP_REASON_LABELS,
  QUICK_EXCLUSION_LABELS,
  QUICK_LIFECYCLE_LABELS,
  QUICK_VERIFICATION_LABELS,
  codeLabel,
  describeOrigin,
  describePolicy,
  describeUnmet,
  formatQuotaBytes,
} from '../composables/quickHistoryLabels.js';

const props = defineProps({
  projectId: { type: Number, default: null },
  active: { type: Boolean, default: true },
});
const emit = defineEmits(['access-lost']);
const { preview, loading, error, load } = useQuickCleanupPreview(
  { projectId: toRef(props, 'projectId'), active: toRef(props, 'active') },
  () => emit('access-lost'),
);

const latestText = computed(() => {
  const latest = preview.value?.latest_scheduled;
  if (!latest) return '无定时快照';
  return `#${latest.capture_seq} · ${codeLabel(QUICK_VERIFICATION_LABELS, latest.verification)}`;
});
const projectedText = computed(() => {
  const value = preview.value;
  if (!value) return '';
  const result = codeLabel(QUICK_CLEANUP_LABELS, value.projected_cleanup_status, '不适用');
  if (!value.projected_cleanup_reason) return result;
  return `${result}（${codeLabel(QUICK_CLEANUP_REASON_LABELS, value.projected_cleanup_reason)}）`;
});
const batchRange = computed(() => {
  const batch = preview.value?.next_batch;
  if (!batch || batch.first_capture_seq === null || batch.last_capture_seq === null) return '无';
  return `#${batch.first_capture_seq}–#${batch.last_capture_seq}`;
});
// 预估只反映读取时服务器保存的策略；之后保存的新策略需要重新读取预估。
const policyText = computed(() => (preview.value ? describePolicy(preview.value.policy).slice(0, 2).join('；') : ''));
</script>

<template>
  <section class="cleanup-preview" aria-labelledby="cleanup-preview-title">
    <div class="cleanup-header">
      <h3 id="cleanup-preview-title">清理预估（当前项目）</h3>
      <el-button :disabled="loading" :loading="loading" @click="load">{{
        preview ? '重新读取清理预估' : '读取清理预估'
      }}</el-button>
    </div>
    <p class="cleanup-note">
      按读取时服务器保存的策略（见下方「依据的保留策略」），假设下一批自动清理成功执行后的结果；读取预估不会删除任何记录。实际清理由后台自动任务按当时的数据和策略执行，可能与本预估不同。
    </p>
    <el-alert v-if="error" type="warning" :title="error" :closable="false" class="cleanup-message" />
    <ul v-if="preview" class="cleanup-facts" aria-live="polite">
      <li>预估时间：{{ preview.evaluated_at }}（UTC）</li>
      <li>依据的保留策略：{{ policyText }}</li>
      <li>项目状态：{{ codeLabel(QUICK_LIFECYCLE_LABELS, preview.lifecycle) }}</li>
      <li>
        自动清理任务：{{
          preview.automatic_cleanup_available ? '在本服务进程中运行' : '未在本服务进程中运行；不会自动清理'
        }}
      </li>
      <li>
        排除原因：{{ preview.exclusion_reason ? codeLabel(QUICK_EXCLUSION_LABELS, preview.exclusion_reason) : '无' }}
      </li>
      <li>最新定时快照：{{ latestText }}</li>
      <li>预计结果：{{ projectedText }}</li>
      <li>按天数规则：{{ describeUnmet(preview.limits_unmet.age) }}</li>
      <li>按容量规则：{{ describeUnmet(preview.limits_unmet.size) }}</li>
      <li>定时：{{ describeOrigin(preview.origins.scheduled) }}</li>
      <li>恢复前保护：{{ describeOrigin(preview.origins.restore_protection) }}（不参与自动清理）</li>
      <li>
        完整计划：删除 {{ preview.full_plan.count }} 条，共 {{ formatQuotaBytes(preview.full_plan.stored_bytes) }}
      </li>
      <li>
        下一批：删除 {{ preview.next_batch.count }} 条，共 {{ formatQuotaBytes(preview.next_batch.stored_bytes) }}；序号
        {{ batchRange
        }}<span v-if="preview.next_batch.partial">（仅为完整计划的一部分，受每批 500 条或 64 MiB 上限限制）</span>
      </li>
      <li>
        执行完整计划后定时快照共 {{ formatQuotaBytes(preview.scheduled_bytes_after_plan) }}；执行下一批后共
        {{ formatQuotaBytes(preview.scheduled_bytes_after_batch) }}
      </li>
    </ul>
  </section>
</template>

<style scoped>
.cleanup-preview {
  margin-block: 20px;
  padding: 16px;
  border: 1px solid var(--color-border);
  border-radius: 8px;
  background: var(--color-bg-card);
  overflow-wrap: anywhere;
}
.cleanup-header {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
}
.cleanup-header h3 {
  margin: 0 auto 0 0;
  font-size: 16px;
}
.cleanup-note {
  color: var(--color-text-secondary);
  line-height: 1.6;
}
.cleanup-message {
  margin-block: 12px;
}
.cleanup-facts {
  margin: 12px 0 0;
  padding-left: 20px;
  line-height: 1.8;
}
@media (max-width: 600px) {
  .cleanup-preview {
    padding: 12px;
  }
}
</style>
