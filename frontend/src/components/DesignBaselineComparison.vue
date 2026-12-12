<script setup>
import { computed, toRef } from 'vue';
import DesignComparisonGroups from './DesignComparisonGroups.vue';
import {
  COMPARISON_CATEGORIES,
  HISTORY_ORIGIN_LABELS,
  comparisonCountText,
  historyCapabilityLabel,
  historyRecordOptionLabel,
  useDesignBaselineComparison,
} from '../composables/useDesignBaselineComparison.js';

const props = defineProps({
  projectId: { type: Number, default: null },
  active: { type: Boolean, default: true },
  rows: { type: Array, default: () => [] },
  page: { type: Number, default: 1 },
  contextVersion: { type: Number, default: 0 },
});
const emit = defineEmits(['access-lost']);
const {
  beforeId,
  afterId,
  formId,
  category,
  forms,
  recordOptions,
  canCompare,
  groups,
  result,
  resultNames,
  reportAvailable,
  loading,
  downloading,
  reportSha256,
  error,
  compare,
  downloadReport,
} = useDesignBaselineComparison(
  {
    projectId: toRef(props, 'projectId'),
    active: toRef(props, 'active'),
    rows: toRef(props, 'rows'),
    page: toRef(props, 'page'),
    contextVersion: toRef(props, 'contextVersion'),
  },
  () => emit('access-lost'),
);

const sourceLabels = { live_history: '本机历史', full_set: '完整备份集' };
const layoutModeLabels = { server_automatic: '服务器自动版式', explicit: '显式版式设置', uncaptured: '未捕获版式' };
// 结果两侧：服务器返回的记录，以及比较时所选记录的名称（快速记录带采集序号）。
const resultSides = computed(() => [
  ['比较起点', result.value?.before, resultNames.value?.before],
  ['比较终点', result.value?.after, resultNames.value?.after],
]);
// 快速记录只含设计数据：在结果上方逐侧说明，不藏在折叠的能力明细里。
const quickSides = computed(() => resultSides.value.filter(([, record]) => record?.kind === 'data_only'));
</script>

<template>
  <section class="comparison-panel" aria-labelledby="baseline-comparison-title">
    <h3 id="baseline-comparison-title">历史差异与 Word 修订摘要</h3>
    <p class="comparison-note">
      行键和 OID
      不能证明删除、导入或恢复前后的连续身份；本页显示对应依据和不确定性，不会猜测重命名。比较只读，不会修改或恢复项目。
    </p>
    <p class="comparison-note">
      可选择当前项目的正式留档或快速记录；已选标签可跨历史页保留。含快速记录的比较只覆盖设计数据，不提供 Word
      修订摘要。比较和下载时服务器都会重新核验记录与管理员权限。
      按所选方向比较，不按创建时间重排；新增、移除和起点/终点值均相对于所选方向解释。
    </p>
    <div class="comparison-selectors">
      <label>
        <span>比较起点</span>
        <el-select
          v-model="beforeId"
          data-test="comparison-before"
          aria-label="比较起点"
          placeholder="选择比较起点记录"
          filterable
          clearable
          :disabled="!active || !projectId"
        >
          <el-option
            v-for="record in recordOptions"
            :key="record.id"
            :value="record.id"
            :label="historyRecordOptionLabel(record)"
          />
        </el-select>
      </label>
      <label>
        <span>比较终点</span>
        <el-select
          v-model="afterId"
          data-test="comparison-after"
          aria-label="比较终点"
          placeholder="选择比较终点记录"
          filterable
          clearable
          :disabled="!active || !projectId"
        >
          <el-option
            v-for="record in recordOptions"
            :key="record.id"
            :value="record.id"
            :label="historyRecordOptionLabel(record)"
          />
        </el-select>
      </label>
    </div>
    <div class="comparison-toolbar">
      <label>
        <span>表单范围</span>
        <el-select
          v-model="formId"
          data-test="comparison-form"
          aria-label="比较表单范围"
          placeholder="全部表单"
          :disabled="!canCompare"
        >
          <el-option :value="''" label="全部表单" />
          <el-option
            v-for="form in forms"
            :key="form.id"
            :value="form.id"
            :label="`${form.name}${form.code ? `（${form.code}）` : ''}`"
          />
        </el-select>
      </label>
      <label>
        <span>差异类别</span>
        <el-select
          v-model="category"
          data-test="comparison-category"
          aria-label="比较差异类别"
          placeholder="全部类别"
          :disabled="!canCompare"
        >
          <el-option :value="''" label="全部类别" />
          <el-option v-for="[value, label] in COMPARISON_CATEGORIES" :key="value" :value="value" :label="label" />
        </el-select>
      </label>
      <el-button
        type="primary"
        data-test="comparison-run"
        :loading="loading"
        :disabled="!canCompare || loading"
        @click="compare"
        >比较所选记录</el-button
      >
      <el-button
        v-if="result"
        data-test="comparison-report"
        :loading="downloading"
        :disabled="downloading || !reportAvailable"
        :aria-describedby="reportAvailable ? undefined : 'baseline-comparison-report-reason'"
        @click="downloadReport"
        >下载 Word 修订摘要</el-button
      >
    </div>
    <p
      v-if="result && !reportAvailable"
      id="baseline-comparison-report-reason"
      class="comparison-note"
      data-test="comparison-report-unavailable"
    >
      含快速记录的比较不提供 Word 修订摘要：修订摘要只为两条正式留档生成。
    </p>
    <p class="comparison-note">
      表单筛选仍保留全局或未放置的变更，有表单关联的差异仅展示所选表单相关部分。改选记录或筛选后，请显式重新比较；不会自动下载报告。
    </p>
    <el-alert v-if="error" :title="error" type="warning" :closable="false" class="comparison-alert" />

    <div v-if="result" data-test="comparison-result" aria-live="polite">
      <h4 data-test="comparison-pair" class="comparison-direction">
        {{ resultNames.before }} → {{ resultNames.after }}
      </h4>
      <p
        v-for="[side, record, name] in quickSides"
        :key="side"
        class="comparison-note"
        data-test="comparison-quick-side"
      >
        {{ side }}是快速记录「{{ name }}」，创建于 {{ record.created_at }}（UTC）。该记录只含设计数据，没有 Word
        原件，也未保存 Logo、附件或独立列宽，这些区域不参与比较。
      </p>
      <div data-test="comparison-counts" class="comparison-counts">
        <p>完整比较：{{ result.overall_summary.total }} 项；当前筛选：{{ result.summary.total }} 项差异。</p>
        <p>完整比较明细：{{ comparisonCountText(result.overall_summary) }}。</p>
        <p>当前筛选明细：{{ comparisonCountText(result.summary) }}。</p>
        <p>计数单位是差异项，不是对象数；同一共享变更在多个表单的引用不重复计数。</p>
        <p v-if="result.summary.total === 0">当前可比较范围无差异；未捕获区域不代表未变化，请同时核对能力提示。</p>
      </div>
      <details class="comparison-metadata">
        <summary>记录来源、能力与校验值（SHA-256，用来核对内容是否变化）</summary>
        <div v-for="[side, record, name] in resultSides" :key="side" class="comparison-record">
          <h5>{{ side }}：{{ name }}</h5>
          <p>
            编号：<code>{{ record.id }}</code
            >；创建时间（UTC）：{{ record.created_at }}
          </p>
          <p>
            {{ historyCapabilityLabel(record) }} · {{ HISTORY_ORIGIN_LABELS[record.origin] }} ·
            {{ sourceLabels[record.storage_source] }}
          </p>
          <p>
            设计校验值：<code>{{ record.content_hash }}</code>
          </p>
          <p>版式来源：{{ record.layout_mode ? layoutModeLabels[record.layout_mode] : '未提供版式来源' }}。</p>
          <p>
            版式校验值：<code>{{ record.layout_hash || '未捕获' }}</code>
          </p>
          <p>
            资源校验值：<code>{{ record.asset_hash || (record.capabilities.assets ? '无资源内容' : '未捕获') }}</code>
          </p>
          <p>
            捕获能力：设计；版式{{ record.capabilities.layout ? '已捕获' : '未捕获' }}；资源{{
              record.capabilities.assets ? '已捕获' : '未捕获'
            }}。
          </p>
          <p v-for="artifact in record.artifacts" :key="artifact.kind">
            {{ artifact.kind.toUpperCase() }} 原件 SHA-256：<code>{{ artifact.sha256 }}</code
            >（{{ artifact.byte_count }} 字节）
          </p>
          <p v-if="!record.artifacts.length">未捕获原件，不提供原件下载。</p>
        </div>
        <p>设计校验值不是原件校验值；原件字节变化不等于设计语义变化，也不证明监管或二进制等价。</p>
      </details>
      <p class="comparison-hash">
        比较结果校验值：<code>{{ result.result_hash }}</code>
      </p>
      <p v-if="reportAvailable" class="comparison-note">
        Word 修订摘要由当前这对留档和筛选单独生成，不是留档原件，也不会改变已保存的 eCRF / aCRF。
      </p>
      <p v-if="reportSha256" class="comparison-hash">
        最近下载的修订摘要 SHA-256：<code>{{ reportSha256 }}</code>
      </p>
      <ul v-if="result.warnings.length" class="comparison-warnings" aria-label="比较限制与警告">
        <li v-for="(warning, index) in result.warnings" :key="index">{{ warning }}</li>
      </ul>
      <DesignComparisonGroups :groups="groups" anchor-prefix="comparison-change" open />
    </div>
  </section>
</template>

<style scoped>
.comparison-panel {
  min-width: 0;
  margin-block: 24px;
  padding: 20px;
  border: 1px solid var(--color-border);
  border-radius: 8px;
  background: var(--color-bg-card);
  color: var(--color-text-primary);
}
.comparison-panel h3 {
  margin-top: 0;
  font-size: 16px;
}
.comparison-note,
.comparison-counts {
  color: var(--color-text-secondary);
  line-height: 1.6;
}
.comparison-selectors {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
}
.comparison-selectors label,
.comparison-toolbar label {
  display: grid;
  gap: 6px;
  min-width: 0;
}
.comparison-selectors .el-select {
  width: 100%;
}
.comparison-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-end;
  gap: 12px;
  margin-block: 16px;
}
.comparison-toolbar label {
  flex: 1 1 180px;
}
.comparison-toolbar .el-button {
  margin-left: 0;
}
.comparison-alert {
  margin-block: 12px;
}
.comparison-direction,
.comparison-record,
.comparison-hash,
.comparison-warnings {
  overflow-wrap: anywhere;
}
.comparison-direction {
  font-size: 16px;
}
.comparison-metadata {
  margin-block: 12px;
  padding: 12px;
  border: 1px solid var(--color-border);
  border-radius: 4px;
}
.comparison-metadata summary {
  cursor: pointer;
  line-height: 1.6;
}
.comparison-record {
  padding-block: 8px;
  border-bottom: 1px solid var(--color-border);
  font-size: 12px;
}
.comparison-record h5 {
  font-size: 14px;
  margin-block: 8px;
}
.comparison-record p,
.comparison-hash {
  line-height: 1.8;
}
.comparison-hash {
  font-size: 12px;
}
.comparison-warnings {
  padding-left: 20px;
  color: var(--color-text-secondary);
  line-height: 1.7;
}
@media (max-width: 600px) {
  .comparison-panel {
    padding: 12px;
  }
  .comparison-selectors {
    grid-template-columns: minmax(0, 1fr);
  }
  .comparison-toolbar label {
    flex-basis: 100%;
  }
}
</style>
