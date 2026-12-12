<script setup>
import { computed, nextTick, ref, toRef, useId } from 'vue';
import DesignComparisonGroups from './DesignComparisonGroups.vue';
import { HISTORY_ORIGIN_LABELS, comparisonCountText } from '../composables/useDesignBaselineComparison.js';
import {
  RESTORE_ADVISORY_LABELS,
  RESTORE_COUNT_COLUMNS,
  RESTORE_EXCLUSION_LABELS,
  RESTORE_PROJECT_FIELD_LABELS,
  RESTORE_TABLES,
  RESTORE_TABLE_LABELS,
  restoreRetirementText,
  shortDigest,
  shortRevision,
} from '../composables/quickHistoryLabels.js';
import { useQuickRestoreReview } from '../composables/useQuickRestoreReview.js';

// C6 S4c-2a/S4c-2b：单条快速记录的恢复预览、被待失效提案上限阻止时的过期提案作废，以及二次确认后的恢复与结果。
// 宿主调用 preview(row) 打开，并以 projectId 作为 key 按项目重建；对话框只在有预览目标时渲染（与宿主详情对话框一致），
// 关闭或离开时清空内容并丢弃在途结果。右上角关闭与 Esc 经 before-close 和「关闭」按钮一样立即关闭：
// Element Plus 要到关闭动画结束后才发出 update:model-value，期间返回的结果不能落进正在关闭的对话框。
// 恢复请求在途或结果未确认时对话框锁定：没有右上角关闭与「关闭」按钮，Esc 与关闭请求都不受理。
const props = defineProps({
  projectId: { type: Number, required: true },
  active: { type: Boolean, default: true },
});
const emit = defineEmits(['access-lost', 'target-missing', 'restored', 'outcome-unknown']);
const {
  visible,
  target,
  result,
  groups,
  refusal,
  loading,
  retiring,
  retirement,
  retirementError,
  phase,
  outcome,
  notice,
  checking,
  checkMessage,
  locked,
  canRepreview,
  canConfirm,
  canRetire,
  preview,
  repreview,
  retire,
  close,
  startConfirm,
  cancelConfirm,
  apply,
  checkOutcome,
} = useQuickRestoreReview(
  { projectId: toRef(props, 'projectId'), active: toRef(props, 'active') },
  {
    onAccessLost: () => emit('access-lost'),
    onTargetMissing: () => emit('target-missing'),
    onRestored: () => emit('restored'),
    onOutcomeUnknown: () => emit('outcome-unknown'),
  },
);
defineExpose({ preview });

// 标题与锚点按实例生成，和页面上的留档比较同时显示时互不跳转。
const idPrefix = `restore-preview-${useId()}`;

const PHASE_TITLES = Object.freeze({ confirm: '确认恢复', sending: '确认恢复' });
const dialogTitle = computed(() => {
  const lead = phase.value === null ? '预览恢复' : (PHASE_TITLES[phase.value] ?? '恢复结果');
  return `${lead}：快速记录 #${target.value.capture_seq}`;
});

const PROJECT_FIELDS = Object.values(RESTORE_PROJECT_FIELD_LABELS);
const CONFIRM_SCOPE =
  `整个项目设计将替换为所审阅快照中的内容，包括项目基本信息的 ${PROJECT_FIELDS.length} 个字段：` +
  `${PROJECT_FIELDS.join('、')}。`;
const CONFIRM_KEPT = Object.freeze([
  '恢复前会先把当前设计保存为一条恢复前保护快照；自动清理不会删除它，需要时可以从它恢复回来。',
  '项目编号、项目在列表中的位置、项目 Logo 与上传文件、项目负责人与生命周期状态（如是否在回收站）保持不变。',
  '浏览器本地保存的版式与草稿不在快照中：既不会被保存，也不会被恢复。',
]);
const CONFIRM_AFTER = Object.freeze([
  '其他浏览器或标签页中已打开的编辑页面会保留尚未保存的输入，但必须重新加载后才能保存。',
  '这次恢复不会运行保留期自动清理。',
]);
const SEND_NOTE = '确认后只发送一次恢复请求；结果确认前不能关闭本窗口，页面不会自动重试。';
const UNKNOWN_NOTE =
  '页面不会再次发送恢复请求，也不把服务器错误或连接中断当作「未执行」：只有查询到这次恢复的完成记录（恢复已完成），' +
  '或服务器写明没有这次恢复的完成记录（未提交），才算确认了结果。确认之前不能关闭本窗口或预览其他记录；' +
  '「查询恢复结果」只读取记录，不会再次恢复。';

// 确认步骤逐条写明恢复范围与后果；失效提案数就是审阅时绑定的全部待失效提案（确认前有变化时服务器拒绝恢复）。
const confirmLines = (retirementCount) => [
  CONFIRM_SCOPE,
  ...CONFIRM_KEPT,
  restoreRetirementText(retirementCount),
  ...CONFIRM_AFTER,
];

function doneLines(receipt) {
  const retired =
    receipt.retired_proposals === 0
      ? '没有 Agent 共享定义变更提案失效。'
      : `${receipt.retired_proposals} 条 Agent 共享定义变更提案已失效。`;
  return [
    `项目设计已恢复为${HISTORY_ORIGIN_LABELS[receipt.target.origin]}快照 #${target.value.capture_seq} 的内容：` +
      `${receipt.actor_username} 于 ${receipt.committed_at}（UTC）提交。`,
    `恢复前的设计已保存为恢复前保护快照 #${receipt.detail.protection_capture_seq}，自动清理不会删除它。`,
    `恢复后的设计版本 ${shortRevision(receipt.resulting_revision)}，` +
      `设计校验值 ${shortDigest(receipt.detail.logical_result_hash)}；${retired}`,
    '其他浏览器或标签页中已打开的编辑页面需要重新加载后才能保存。',
    `请求编号 ${receipt.request_id}。`,
  ];
}

// 进入确认步骤时焦点落在「返回审阅」（Enter 不会确认恢复）；返回审阅后焦点回到「确认恢复…」。
const backButton = ref(null);
const confirmEntry = ref(null);
async function openConfirm() {
  startConfirm();
  await nextTick();
  backButton.value?.ref?.focus();
}
async function backToReview() {
  cancelConfirm();
  await nextTick();
  confirmEntry.value?.ref?.focus();
}

const targetText = (item) =>
  `${HISTORY_ORIGIN_LABELS[item.origin]}快照 #${item.capture_seq}，创建于 ${item.created_at}（UTC）；` +
  `采集时设计版本 ${shortRevision(item.source_revision)}，设计校验值 ${shortDigest(item.content_hash)}。`;
const countText = (counts) => `共 ${counts.total} 项差异：${comparisonCountText(counts)}。`;

// 改号重建的原编号按数据类别分行列出。
function reboundLines(rebound) {
  return RESTORE_TABLES.map((table) => [table, rebound.filter((item) => item.table === table)])
    .filter(([, items]) => items.length > 0)
    .map(([table, items]) => `${RESTORE_TABLE_LABELS[table]}：${items.map((item) => `#${item.key}`).join('、')}`);
}
</script>

<template>
  <el-dialog
    v-if="target"
    :model-value="visible"
    :title="dialogTitle"
    width="min(960px, calc(100vw - 24px))"
    append-to-body
    :close-on-click-modal="false"
    :close-on-press-escape="!locked"
    :show-close="!locked"
    :before-close="close"
    @update:model-value="close"
  >
    <div class="restore-review">
      <p v-if="phase === null" class="restore-note">预览不会修改项目设计；只有在二次确认后才会执行恢复。</p>
      <p v-if="loading" class="restore-note" role="status">正在生成恢复预览…</p>
      <el-alert
        v-if="refusal"
        :title="refusal.message"
        type="warning"
        :closable="false"
        show-icon
        data-test="restore-refusal"
      />

      <section
        v-if="refusal?.kind === 'proposals'"
        class="restore-section"
        data-test="restore-retirement"
        :aria-labelledby="`${idPrefix}-retirement`"
      >
        <h4 :id="`${idPrefix}-retirement`">作废过期提案</h4>
        <p class="restore-note">
          本页可以把过期超过 2 小时、仍为待审批或已批准且尚未应用的提案标记为已拒绝（每次最多 5000
          条）；只在你确认后执行一次，不会自动执行或重试。未过期或过期不足 2 小时的提案不受影响。
        </p>
        <p v-for="(line, index) in retirement?.lines ?? []" :key="index">{{ line }}</p>
        <el-alert v-if="retirementError" :title="retirementError" type="warning" :closable="false" show-icon />
        <el-button v-if="canRetire" type="warning" :loading="retiring" @click="retire">{{
          retirement ? '再次作废过期提案…' : '作废过期提案…'
        }}</el-button>
      </section>

      <section
        v-if="phase === 'confirm'"
        class="restore-section"
        data-test="restore-confirm"
        :aria-labelledby="`${idPrefix}-confirm`"
      >
        <h4 :id="`${idPrefix}-confirm`">确认恢复到快速记录 #{{ target.capture_seq }}</h4>
        <ul class="restore-list">
          <li v-for="line in confirmLines(result.retirement_count)" :key="line">{{ line }}</li>
        </ul>
        <p>{{ SEND_NOTE }}</p>
      </section>
      <p v-if="phase === 'sending'" class="restore-note" role="status" data-test="restore-sending">
        正在恢复…结果返回前不能关闭本窗口，页面不会自动重试。
      </p>
      <section
        v-if="phase === 'unknown'"
        class="restore-section"
        data-test="restore-unknown"
        :aria-labelledby="`${idPrefix}-unknown`"
      >
        <h4 :id="`${idPrefix}-unknown`">恢复结果未确认</h4>
        <el-alert :title="outcome.message" type="error" :closable="false" show-icon />
        <p>{{ UNKNOWN_NOTE }}</p>
        <p class="restore-note" role="status">{{ checking ? '正在查询恢复结果…' : checkMessage }}</p>
      </section>
      <el-alert
        v-if="phase === 'refused'"
        :title="outcome.message"
        type="warning"
        :closable="false"
        show-icon
        data-test="restore-apply-refusal"
      />
      <section
        v-if="phase === 'done'"
        class="restore-section"
        data-test="restore-done"
        :aria-labelledby="`${idPrefix}-done`"
      >
        <h4 :id="`${idPrefix}-done`">恢复已完成</h4>
        <p v-for="line in doneLines(outcome)" :key="line">{{ line }}</p>
      </section>
      <el-alert
        v-if="notice && phase === null"
        :title="notice"
        type="warning"
        :closable="false"
        show-icon
        data-test="restore-busy"
      />

      <div v-if="result && phase === null" data-test="restore-preview">
        <section class="restore-section" :aria-labelledby="`${idPrefix}-target`">
          <h4 :id="`${idPrefix}-target`">恢复目标</h4>
          <p>{{ targetText(result.target) }}</p>
          <p>
            这次审阅约 10 分钟内有效（至
            {{ result.expiresAt }}，UTC，以服务器为准），须在有效期内确认恢复；过期后需要重新预览。
          </p>
          <p>恢复会把项目基本信息（如名称、试验名称、方案编号、CRF 版本）和下列设计数据改为快照中的内容。</p>
          <p class="restore-hash">
            恢复后的设计校验值：<code>{{ result.logical_result_hash }}</code>
          </p>
        </section>

        <section class="restore-section" :aria-labelledby="`${idPrefix}-counts`">
          <h4 :id="`${idPrefix}-counts`">逐类变化</h4>
          <div class="restore-table-scroll" role="region" tabindex="0" :aria-labelledby="`${idPrefix}-counts`">
            <table class="restore-counts" data-test="restore-counts">
              <thead>
                <tr>
                  <th scope="col">数据类别</th>
                  <th v-for="[key, label] in RESTORE_COUNT_COLUMNS" :key="key" scope="col">{{ label }}</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="row in result.tables" :key="row.table">
                  <th scope="row">{{ RESTORE_TABLE_LABELS[row.table] }}</th>
                  <td v-for="[key] in RESTORE_COUNT_COLUMNS" :key="key">{{ row[key] }}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <ul class="restore-list">
            <li>
              保留（编号不变）：编号相同（子表还须属于同一上级；访视-表单关联还须指向同一表单）的记录保留编号，内容改为快照中的值。
            </li>
            <li>按快照新建：快照中的其他记录按快照内容以新编号写入。</li>
            <li>删除：当前的其他记录被删除。</li>
            <li>
              改号重建：快照和当前都有这个编号，但不是同一条记录（例如所属上级不同）：当前记录删除，快照记录以新编号重建；这些记录已分别计入「按快照新建」和「删除」。
            </li>
          </ul>
          <details v-if="result.rebound.length" class="restore-rebound">
            <summary>改号重建的原编号（共 {{ result.rebound.length }} 条）</summary>
            <p v-for="line in reboundLines(result.rebound)" :key="line">{{ line }}</p>
          </details>
          <p v-else>没有需要改号重建的记录。</p>
        </section>

        <section class="restore-section" :aria-labelledby="`${idPrefix}-changes`">
          <h4 :id="`${idPrefix}-changes`">差异明细</h4>
          <p class="restore-note">
            方向为当前设计 →
            恢复后设计：起点值是当前设计，终点值是恢复后设计；「新增」是恢复后才有的内容，「移除」是恢复后不再有的内容。计数单位是差异项，不是对象数。
          </p>
          <p>{{ countText(result.comparison.overall_summary) }}</p>
          <ul v-if="result.comparison.warnings.length" class="restore-list" aria-label="比较限制与警告">
            <li v-for="(warning, index) in result.comparison.warnings" :key="index">{{ warning }}</li>
          </ul>
          <DesignComparisonGroups :groups="groups" :anchor-prefix="`${idPrefix}-change`" />
        </section>

        <section class="restore-section" :aria-labelledby="`${idPrefix}-proposals`">
          <h4 :id="`${idPrefix}-proposals`">Agent 共享定义变更提案</h4>
          <p>{{ restoreRetirementText(result.retirement_count) }}</p>
        </section>

        <section class="restore-section" :aria-labelledby="`${idPrefix}-exclusions`">
          <h4 :id="`${idPrefix}-exclusions`">不会恢复的内容</h4>
          <ul class="restore-list">
            <li v-for="code in result.exclusions" :key="code">{{ RESTORE_EXCLUSION_LABELS[code] }}</li>
          </ul>
        </section>
        <el-alert
          v-for="code in result.advisories"
          :key="code"
          :title="RESTORE_ADVISORY_LABELS[code]"
          type="warning"
          :closable="false"
          show-icon
          data-test="restore-advisory"
        />
      </div>
    </div>
    <template #footer>
      <template v-if="phase === 'confirm'">
        <el-button ref="backButton" @click="backToReview">返回审阅</el-button>
        <el-button type="danger" @click="apply">确认恢复</el-button>
      </template>
      <el-button v-else-if="phase === 'sending'" type="danger" loading>正在恢复</el-button>
      <el-button v-else-if="phase === 'unknown'" type="primary" :loading="checking" @click="checkOutcome"
        >查询恢复结果</el-button
      >
      <template v-else>
        <el-button v-if="canRepreview" @click="repreview">重新预览</el-button>
        <el-button v-if="canConfirm" ref="confirmEntry" type="danger" @click="openConfirm">{{
          notice ? '再次确认恢复…' : '确认恢复…'
        }}</el-button>
        <el-button type="primary" @click="close">关闭</el-button>
      </template>
    </template>
  </el-dialog>
</template>

<style scoped>
.restore-review {
  min-width: 0;
  color: var(--color-text-primary);
  line-height: 1.7;
  overflow-wrap: anywhere;
}
.restore-note,
.restore-list {
  color: var(--color-text-secondary);
}
.restore-section {
  margin-block: 16px;
}
.restore-section h4 {
  margin-block: 12px 8px;
  font-size: 15px;
}
.restore-hash code {
  font-size: 12px;
}
.restore-table-scroll {
  max-width: 100%;
  overflow-x: auto;
}
.restore-counts {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}
.restore-counts th,
.restore-counts td {
  padding: 6px 10px;
  border: 1px solid var(--color-border);
  text-align: right;
  white-space: nowrap;
}
.restore-counts th:first-child {
  text-align: left;
}
.restore-counts thead th {
  background: var(--color-bg-subtle);
}
.restore-list {
  padding-left: 20px;
}
.restore-rebound summary {
  cursor: pointer;
}
@media (max-width: 600px) {
  .restore-counts th,
  .restore-counts td {
    padding: 4px 6px;
  }
}
</style>
