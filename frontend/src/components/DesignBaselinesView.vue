<script setup>
import { computed, onActivated, onDeactivated, onMounted, ref, watch } from 'vue';
import DesignBaselinePreview from './DesignBaselinePreview.vue';
import DesignBaselineComparison from './DesignBaselineComparison.vue';
import QuickHistoryControls from './QuickHistoryControls.vue';
import QuickCleanupPreview from './QuickCleanupPreview.vue';
import QuickRestoreReceipts from './QuickRestoreReceipts.vue';
import QuickRestoreReviewDialog from './QuickRestoreReviewDialog.vue';
import SystemBackupsPanel from './SystemBackupsPanel.vue';
import SystemRecoveryPanel from './SystemRecoveryPanel.vue';
import { useDesignBaselines } from '../composables/useDesignBaselines.js';
import { HISTORY_ORIGIN_LABELS, historyCapabilityLabel } from '../composables/useDesignBaselineComparison.js';
import { isRestoreReceiptItem, shortDigest, shortRevision } from '../composables/quickHistoryLabels.js';
import { baselineTables } from '../composables/designBaselinePreview.js';
import { formatBytes } from '../composables/byteSize.js';

const active = ref(false);
const {
  projects,
  projectsTotal,
  projectPage,
  projectId,
  rows,
  total,
  formalTotal,
  quickTotal,
  page,
  loading,
  context,
  label,
  remark,
  manualWeights,
  columnWidths,
  creating,
  opening,
  stale,
  pending,
  detail,
  deleting,
  error,
  loadProjects,
  loadHistory,
  openCapture,
  resetCapture,
  toggleWidths,
  setWeight,
  submit,
  queryRequest,
  showDetail,
  remove,
  removeQuick,
  download,
} = useDesignBaselines(active);
const comparisonContextVersion = ref(0);
// Preserve every departure even when parent renders coalesce A -> B -> A.
watch(
  [projectId, active],
  () => {
    comparisonContextVersion.value += 1;
  },
  { flush: 'sync' },
);
const previewForm = ref(null);
// 恢复预览对话框按项目重建（以 projectId 为 key），快速记录行通过它的 preview(row) 打开预览。
const restoreReview = ref(null);
const previewRestore = (row) => restoreReview.value.preview(row);
// C6 S4c-2b：确认恢复完成后刷新比较上下文、历史第一页、项目列表与恢复回执，自动快照状态只在展开时重读；
// 恢复结果未确认时只重读恢复回执。这些都是只读请求，恢复请求本身不会重发。
const controls = ref(null);
const receipts = ref(null);
function onRestored() {
  comparisonContextVersion.value += 1;
  void loadHistory(1);
  void loadProjects(projectPage.value);
  void receipts.value?.reload();
  void controls.value?.refreshIfOpen();
}
const tables = computed(() => baselineTables(previewForm.value));
const textLocked = computed(() => creating.value || Boolean(pending.value));
const canCreate = computed(
  () => context.value && !creating.value && !pending.value && !stale.value && columnWidths.value && label.value.trim(),
);
// 自动快照状态、清理预估或恢复回执被 401/403 拒绝：与留档列表的拒绝一样清空项目选择和项目列表。
function loseArchiveAccess() {
  projectId.value = null;
  projects.value = [];
}
// 恢复使当时全部待审批或已批准、尚未应用的共享定义变更提案失效，所以 0 条表示当时没有这类提案。
const retiredProposalsText = (count) =>
  count === 0
    ? '该次恢复时项目中没有待审批或已批准、尚未应用的 Agent 共享定义变更提案，没有提案失效，'
    : `该次恢复使项目中全部待审批或已批准、尚未应用的 Agent 共享定义变更提案失效（共 ${count} 条，含未过期的），`;
// 服务器只为恢复前保护快照的详情附带保存它的那次恢复回执；格式不符或指向其他快照时不显示内容。
const detailReceipt = computed(() => {
  const receipt = detail.value.restore_receipt;
  if (receipt === null) return '恢复回执：无记录';
  if (!isRestoreReceiptItem(receipt)) return '恢复回执格式不正确，未显示';
  if (receipt.protection.id !== detail.value.id) return '恢复回执与这条快照不对应，未显示';
  return [
    `这条恢复前保护快照由 ${receipt.actor_username} 于 ${receipt.committed_at}（UTC）执行的恢复保存；`,
    `恢复目标为${HISTORY_ORIGIN_LABELS[receipt.target.origin]}快照（设计校验值 ${shortDigest(receipt.target.content_hash)}），`,
    retiredProposalsText(receipt.retired_proposals),
    `恢复后版本 ${shortRevision(receipt.resulting_revision)}，请求编号 ${receipt.request_id}。`,
  ].join('');
});
onMounted(() => {
  active.value = true;
});
onActivated(() => {
  active.value = true;
});
onDeactivated(() => {
  active.value = false;
});
</script>

<template>
  <section class="archive-page">
    <header class="archive-header">
      <div>
        <h2>备份与留档</h2>
        <p>正式留档保存一份不可变设计和 eCRF / aCRF 两份 Word 原件；普通导出不会自动留档。</p>
      </div>
    </header>
    <el-alert
      type="info"
      :closable="false"
      show-icon
      title="正式留档保存双份原件。快速记录由服务器后台的自动快照任务生成（后台任务运行时约每 5 分钟检查一轮），只含设计数据；本页可查看快速记录、逐条永久删除，或预览后经二次确认恢复到某条快速记录，实际运行情况请展开下方「自动快照状态（全局）」查看。产品数据库交换文件不含历史及原件，不是完整系统备份；手动正式留档不会自动清理。"
    />
    <QuickHistoryControls ref="controls" :active="active" @access-lost="loseArchiveAccess" />
    <SystemBackupsPanel :active="active" @access-lost="loseArchiveAccess" />
    <SystemRecoveryPanel :active="active" @access-lost="loseArchiveAccess" />
    <div class="project-toolbar">
      <span id="archive-project-label">目标项目</span>
      <el-select
        v-model="projectId"
        clearable
        placeholder="选择活动项目"
        data-test="archive-project"
        aria-labelledby="archive-project-label"
      >
        <el-option
          v-for="project in projects"
          :key="project.id"
          :value="project.id"
          :label="`${project.name}（${project.owner_username || '无归属'}）`"
        />
      </el-select>
      <el-button @click="loadProjects(projectPage)">刷新项目</el-button>
      <el-pagination
        v-if="projectsTotal > 100"
        small
        layout="prev, pager, next"
        :page-size="100"
        :total="projectsTotal"
        :current-page="projectPage"
        @current-change="loadProjects"
      />
    </div>
    <el-alert v-if="error" type="warning" :title="error" :closable="false" class="archive-message" />
    <div class="list-toolbar">
      <h3>历史记录</h3>
      <span aria-live="polite">正式 {{ formalTotal }} 条 · 快速 {{ quickTotal }} 条</span>
      <el-button
        type="primary"
        :disabled="!projectId || Boolean(context) || opening"
        :loading="opening"
        @click="openCapture"
        >新建正式留档</el-button
      >
      <el-button :disabled="!projectId" @click="loadHistory(page)">刷新记录</el-button>
    </div>
    <p class="history-note">正式留档在前；快速记录按采集序号倒序。不是时间轴，列表元数据不代表完整性已验证。</p>
    <el-table
      v-loading="loading"
      :data="rows"
      empty-text="当前无历史记录，请选择项目或创建正式留档"
      class="archive-table"
    >
      <el-table-column prop="label" label="记录标签" min-width="160" />
      <el-table-column label="类型与来源" min-width="250">
        <template #default="{ row }">
          <div>{{ historyCapabilityLabel(row) }} · {{ HISTORY_ORIGIN_LABELS[row.origin] }}</div>
          <template v-if="row.kind === 'data_only'">
            <div>#{{ row.capture_seq }}</div>
            <div>存储 {{ formatBytes(row.stored_bytes) }} / 展开 {{ formatBytes(row.expanded_bytes) }}</div>
          </template>
        </template>
      </el-table-column>
      <el-table-column prop="created_at" label="创建时间（UTC）" min-width="210" />
      <el-table-column prop="creator_name" label="创建人" min-width="100" />
      <el-table-column label="原件与操作" min-width="360">
        <template #default="{ row }">
          <el-button link type="primary" @click="showDetail(row)">查看设计</el-button>
          <template v-if="row.kind === 'formal_pair'">
            <el-button link type="primary" @click="download(row, 'ecrf')">下载 eCRF</el-button>
            <el-button link type="primary" @click="download(row, 'acrf')">下载 aCRF</el-button>
            <el-button link type="danger" :disabled="deleting" @click="remove(row)">删除整对</el-button>
          </template>
          <!-- 列定义会以空行（row = {}）渲染一次插槽，片段内的按钮会被放进表格隐藏区域：快速记录操作只为 data_only 行渲染。 -->
          <template v-else-if="row.kind === 'data_only'">
            <el-button link type="primary" :aria-label="`预览恢复记录 #${row.capture_seq}`" @click="previewRestore(row)"
              >预览恢复</el-button
            >
            <el-button
              link
              type="danger"
              :disabled="deleting"
              :aria-label="`删除记录 #${row.capture_seq}`"
              @click="removeQuick(row)"
              >删除记录</el-button
            >
          </template>
        </template>
      </el-table-column>
    </el-table>
    <el-pagination
      v-if="total > 20 || page > 1"
      :current-page="page"
      :page-size="20"
      :total="total"
      layout="prev, pager, next, total"
      @current-change="loadHistory"
    />

    <QuickCleanupPreview
      v-if="projectId"
      :key="projectId"
      :active="active"
      :project-id="projectId"
      @access-lost="loseArchiveAccess"
    />

    <QuickRestoreReceipts
      v-if="projectId"
      ref="receipts"
      :key="projectId"
      :active="active"
      :project-id="projectId"
      :rows="rows"
      @show-record="showDetail"
      @access-lost="loseArchiveAccess"
    />

    <QuickRestoreReviewDialog
      v-if="projectId"
      ref="restoreReview"
      :key="projectId"
      :active="active"
      :project-id="projectId"
      @access-lost="loseArchiveAccess"
      @target-missing="loadHistory(page)"
      @restored="onRestored"
      @outcome-unknown="receipts?.reload()"
    />

    <DesignBaselineComparison
      :key="projectId || 'no-project'"
      :active="active"
      :project-id="projectId"
      :rows="rows"
      :page="page"
      :context-version="comparisonContextVersion"
      @access-lost="projectId = null"
    />

    <section v-if="context" class="capture-card" aria-labelledby="capture-title">
      <h3 id="capture-title">新建正式留档</h3>
      <p>本次仅保存服务器上已提交的设计、标注和 Logo；不会取得其他浏览器的草稿或列宽，也不会修改项目 CRF 版本。</p>
      <el-form label-position="top" :disabled="textLocked">
        <el-form-item label="留档标签">
          <el-input v-model="label" maxlength="100" show-word-limit data-test="archive-label" aria-label="留档标签" />
        </el-form-item>
        <el-form-item label="备注">
          <el-input
            v-model="remark"
            type="textarea"
            :rows="2"
            maxlength="2000"
            show-word-limit
            data-test="archive-remark"
            aria-label="留档备注"
          />
        </el-form-item>
      </el-form>
      <div class="hash-line">
        设计校验值（SHA-256，用来核对设计未变化）：<code>{{ context.content_hash }}</code>
      </div>
      <img v-if="context.logo_data_url" :src="context.logo_data_url" class="capture-logo" alt="本次冻结的项目 Logo" />
      <DesignBaselinePreview
        :key="context.source_revision"
        :snapshot="context.snapshot"
        :column-widths="columnWidths || {}"
        @form-change="previewForm = $event"
      />
      <details class="width-editor">
        <summary>本次独立列宽设置（默认服务器自动版式）</summary>
        <p>勾选表格后输入各列的相对宽度；例如 30、70 表示三七分。仅影响本次两份原件，不读取或覆盖设计器缓存。</p>
        <div v-for="table in tables" :key="table.key" class="table-width-row">
          <el-checkbox
            :model-value="Boolean(manualWeights[table.key])"
            :disabled="textLocked"
            @change="toggleWidths(table, $event)"
            >{{ table.label }} · 手动列宽</el-checkbox
          >
          <div v-if="manualWeights[table.key]" class="column-weights">
            <label v-for="(value, index) in manualWeights[table.key]" :key="index">
              第 {{ index + 1 }} 列
              <el-input-number
                :model-value="value"
                :min="1"
                :max="1000"
                :precision="3"
                :disabled="textLocked"
                :aria-label="`${table.label}第${index + 1}列相对宽度`"
                @update:model-value="setWeight(table.key, index, $event)"
              />
            </label>
          </div>
        </div>
        <p v-if="!columnWidths" role="alert">请为所有手动列宽输入正数后再创建。</p>
      </details>
      <el-alert
        v-if="stale"
        type="warning"
        :closable="false"
        title="设计已变化。请重新加载预览并核对；标签和备注将保留，独立列宽需要重新设置。"
      />
      <div v-if="pending" class="request-state" aria-live="polite">
        <p>
          请求编号：<code>{{ pending.body.request_id }}</code>
        </p>
        <p>
          状态：{{
            pending.status === 'failed'
              ? '未完成，可显式重试'
              : pending.status === 'deleted'
                ? '留档已删除'
                : '待核对；不会自动重试'
          }}。关闭页面不会撤销已经发出的生成请求。
        </p>
        <el-button :disabled="creating" @click="queryRequest">查询请求状态</el-button>
        <el-button
          v-if="pending.status === 'failed' || pending.status === 'pending'"
          :disabled="creating"
          @click="submit(true)"
          >显式重试同一请求</el-button
        >
      </div>
      <div class="capture-actions">
        <el-button :disabled="creating" @click="resetCapture">取消新建</el-button>
        <el-button v-if="stale || pending" :disabled="creating" @click="openCapture({ preserveText: true })"
          >重新加载预览</el-button
        >
        <el-button type="primary" :disabled="!canCreate" :loading="creating" @click="submit(false)"
          >生成并保存双份原件</el-button
        >
      </div>
    </section>

    <el-dialog
      v-if="detail"
      :model-value="true"
      :title="detail.kind === 'data_only' ? '快速历史设计' : '正式留档设计'"
      width="min(1100px, calc(100vw - 24px))"
      append-to-body
      @update:model-value="detail = null"
    >
      <h3>{{ detail.label }}</h3>
      <p>{{ detail.remark || '无备注' }}</p>
      <div class="hash-line">
        设计校验值：<code>{{ detail.content_hash }}</code>
      </div>
      <template v-if="detail.kind === 'data_only'">
        <p>
          仅设计数据 · {{ HISTORY_ORIGIN_LABELS[detail.origin] }} · #{{ detail.capture_seq }}；存储
          {{ formatBytes(detail.stored_bytes) }} / 展开 {{ formatBytes(detail.expanded_bytes) }}
        </p>
        <p>快速记录没有 Word 原件，也未保存 Logo、附件或独立列宽；下方只读预览使用自动列宽，不代表保存的交付排版。</p>
        <div class="hash-line">
          可恢复设计校验值（不含项目列表位置与 Logo 等文件引用，仅用于核对内容）：<code>{{
            detail.restorable_hash
          }}</code>
        </div>
        <p v-if="detail.origin === 'restore_protection'" data-test="detail-restore-receipt">{{ detailReceipt }}</p>
      </template>
      <template v-else>
        <div class="hash-line">
          版式校验值：<code>{{ detail.layout_hash }}</code>
        </div>
        <div v-for="artifact in detail.artifacts" :key="artifact.kind" class="hash-line">
          {{ artifact.kind.toUpperCase() }} · {{ formatBytes(artifact.byte_count) }} ·
          <code>{{ artifact.sha256 }}</code>
        </div>
      </template>
      <DesignBaselinePreview
        :snapshot="detail.snapshot"
        :column-widths="detail.kind === 'data_only' ? {} : detail.column_widths"
      />
      <template #footer><el-button @click="detail = null">关闭</el-button></template>
    </el-dialog>
  </section>
</template>

<style scoped>
.archive-page {
  padding: 8px;
  min-width: 0;
  color: var(--color-text-primary);
}
.archive-header h2 {
  margin: 0;
  font-size: 20px;
}
.archive-header p,
.history-note,
.capture-card p,
.width-editor p {
  color: var(--color-text-secondary);
  line-height: 1.6;
}
.project-toolbar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
  margin-block: 20px;
}
.project-toolbar .el-select {
  width: 340px;
  max-width: 100%;
}
.list-toolbar {
  flex-wrap: wrap;
}
.list-toolbar h3 {
  margin: 0 auto 0 0;
  font-size: 16px;
}
.archive-table {
  width: 100%;
}
.archive-message {
  margin-block: 12px;
}
.capture-card {
  margin-block: 24px;
  padding: 20px;
  border: 1px solid var(--color-border);
  border-radius: 8px;
  background: var(--color-bg-card);
}
.capture-card h3 {
  margin-top: 0;
}
.capture-logo {
  display: block;
  max-width: 220px;
  max-height: 80px;
  object-fit: contain;
  margin-block: 12px;
}
.hash-line {
  font-size: 12px;
  line-height: 1.8;
  overflow-wrap: anywhere;
}
.width-editor {
  margin-block: 16px;
  padding: 12px;
  border: 1px solid var(--color-border);
  border-radius: 4px;
}
.width-editor summary {
  cursor: pointer;
}
.table-width-row {
  margin-block: 12px;
}
.column-weights {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
}
.column-weights label {
  display: grid;
  gap: 4px;
  font-size: 12px;
}
.request-state {
  margin-block: 12px;
  overflow-wrap: anywhere;
}
.capture-actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 16px;
}
.capture-actions .el-button {
  margin-left: 0;
}
@media (max-width: 600px) {
  .capture-card {
    padding: 12px;
  }
  .project-toolbar .el-select {
    width: 100%;
  }
}
</style>
