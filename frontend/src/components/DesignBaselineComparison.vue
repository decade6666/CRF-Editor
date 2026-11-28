<script setup>
import { toRef } from 'vue';
import { formatComparisonValue, useDesignBaselineComparison } from '../composables/useDesignBaselineComparison.js';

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

const categories = [
  ['semantic', '设计语义'],
  ['layout', '版式'],
  ['order', '顺序'],
  ['delivery', '交付文件'],
];
const operations = { added: '新增', removed: '移除', changed: '属性变化', moved: '移动' };
const categoryLabels = Object.fromEntries(categories);
const matchingLabels = {
  row_key: '按留档行键对应（未证实连续身份）',
  unmatched: '未匹配；按新增或移除展示',
  record_metadata: '留档元数据对应（不判定设计实体身份）',
};
const confidenceLabels = {
  unverified: '未证实身份',
  ambiguous: '身份存在歧义，需人工核对',
  not_applicable: '不适用实体身份判断',
};
const originLabels = { manual: '手动', scheduled: '定时', restore_protection: '恢复前保护' };
const sourceLabels = { live_history: '本机历史', full_set: '完整备份集' };
const layoutModeLabels = { server_automatic: '服务器自动版式', explicit: '显式版式设置', uncaptured: '未捕获版式' };
const countLabels = {
  added: '新增',
  removed: '移除',
  changed: '属性变化',
  moved: '移动',
  semantic: '设计语义',
  layout: '版式',
  order: '顺序',
  delivery: '交付文件',
  uncertain: '身份待核对',
};
const countText = (counts) =>
  Object.entries(countLabels)
    .map(([key, label]) => `${label} ${counts[key]}`)
    .join('；');
</script>

<template>
  <section class="comparison-panel" aria-labelledby="baseline-comparison-title">
    <h3 id="baseline-comparison-title">历史差异与 Word 修订摘要</h3>
    <p class="comparison-note">
      行键和 OID
      不能证明删除、导入或恢复前后的连续身份；本页显示对应依据和不确定性，不会猜测重命名。比较只读，不会修改或恢复项目。
    </p>
    <p class="comparison-note">
      仅可选择当前正式留档；已选标签可跨历史页保留。比较和下载时服务器都会重新核验记录与管理员权限。
      按所选方向比较，不按创建时间重排；新增、移除和起点/终点值均相对于所选方向解释。
    </p>
    <div class="comparison-selectors">
      <label>
        <span>比较起点</span>
        <el-select
          v-model="beforeId"
          data-test="comparison-before"
          aria-label="比较起点"
          placeholder="选择比较起点留档"
          filterable
          clearable
          :disabled="!active || !projectId"
        >
          <el-option
            v-for="record in recordOptions"
            :key="record.id"
            :value="record.id"
            :label="`${record.label} · ${record.created_at}`"
          />
        </el-select>
      </label>
      <label>
        <span>比较终点</span>
        <el-select
          v-model="afterId"
          data-test="comparison-after"
          aria-label="比较终点"
          placeholder="选择比较终点留档"
          filterable
          clearable
          :disabled="!active || !projectId"
        >
          <el-option
            v-for="record in recordOptions"
            :key="record.id"
            :value="record.id"
            :label="`${record.label} · ${record.created_at}`"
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
          <el-option v-for="[value, label] in categories" :key="value" :value="value" :label="label" />
        </el-select>
      </label>
      <el-button
        type="primary"
        data-test="comparison-run"
        :loading="loading"
        :disabled="!canCompare || loading"
        @click="compare"
        >比较留档</el-button
      >
      <el-button
        v-if="result"
        data-test="comparison-report"
        :loading="downloading"
        :disabled="downloading"
        @click="downloadReport"
        >下载 Word 修订摘要</el-button
      >
    </div>
    <p class="comparison-note">
      表单筛选仍保留全局或未放置的变更，有表单关联的差异仅展示所选表单相关部分。改变留档或筛选后，请显式重新比较；不会自动下载报告。
    </p>
    <el-alert v-if="error" :title="error" type="warning" :closable="false" class="comparison-alert" />

    <div v-if="result" data-test="comparison-result" aria-live="polite">
      <h4 data-test="comparison-pair" class="comparison-direction">
        {{ result.before.label }} → {{ result.after.label }}
      </h4>
      <div data-test="comparison-counts" class="comparison-counts">
        <p>完整比较：{{ result.overall_summary.total }} 项；当前筛选：{{ result.summary.total }} 项差异。</p>
        <p>完整比较明细：{{ countText(result.overall_summary) }}。</p>
        <p>当前筛选明细：{{ countText(result.summary) }}。</p>
        <p>计数单位是差异项，不是对象数；同一共享变更在多个表单的引用不重复计数。</p>
        <p v-if="result.summary.total === 0">当前可比较范围无差异；未捕获区域不代表未变化，请同时核对能力提示。</p>
      </div>
      <details class="comparison-metadata">
        <summary>留档来源、能力与校验值（SHA-256，用来核对内容是否变化）</summary>
        <div
          v-for="[side, record] in [
            ['比较起点', result.before],
            ['比较终点', result.after],
          ]"
          :key="side"
          class="comparison-record"
        >
          <h5>{{ side }}：{{ record.label }}</h5>
          <p>
            编号：<code>{{ record.id }}</code
            >；创建时间（UTC）：{{ record.created_at }}
          </p>
          <p>
            {{ record.kind === 'formal_pair' ? '正式双原件' : '仅设计数据' }} · {{ originLabels[record.origin] }} ·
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
      <p class="comparison-note">
        Word 修订摘要由当前这对留档和筛选单独生成，不是留档原件，也不会改变已保存的 eCRF / aCRF。
      </p>
      <p v-if="reportSha256" class="comparison-hash">
        最近下载的修订摘要 SHA-256：<code>{{ reportSha256 }}</code>
      </p>
      <ul v-if="result.warnings.length" class="comparison-warnings" aria-label="比较限制与警告">
        <li v-for="(warning, index) in result.warnings" :key="index">{{ warning }}</li>
      </ul>
      <details v-for="group in groups" :key="group.key" open class="comparison-group">
        <summary>{{ group.label }} · {{ group.changes.length + group.references.length }} 项相关差异</summary>
        <p v-if="!group.changes.length && !group.references.length" class="comparison-note">当前范围无差异。</p>
        <ul v-if="group.references.length" class="comparison-references">
          <li v-for="change in group.references" :key="change.id">
            <a :href="`#comparison-change-${change.id}`" data-test="comparison-reference"
              >引用共享明细：{{ change.label }} · {{ change.attribute_label }}</a
            >
          </li>
        </ul>
        <article
          v-for="change in group.changes"
          :id="`comparison-change-${change.id}`"
          :key="change.id"
          class="comparison-change"
        >
          <h5>
            {{ change.label }}<span v-if="change.oid">（OID：{{ change.oid }}）</span> · {{ change.attribute_label }}
          </h5>
          <p>
            {{ operations[change.operation] }} · {{ categoryLabels[change.category] }} · {{ change.entity }} #{{
              change.key
            }}
          </p>
          <p>{{ matchingLabels[change.matching_basis] }}；{{ confidenceLabels[change.confidence] }}。</p>
          <p>涉及表单编号：{{ change.form_ids.length ? change.form_ids.join('、') : '全局或未放置' }}。</p>
          <div class="comparison-values">
            <div>
              <strong>起点值</strong>
              <pre tabindex="0" aria-label="起点值">{{
                formatComparisonValue(change.before, change.before_present)
              }}</pre>
            </div>
            <div>
              <strong>终点值</strong>
              <pre tabindex="0" aria-label="终点值">{{
                formatComparisonValue(change.after, change.after_present)
              }}</pre>
            </div>
          </div>
        </article>
      </details>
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
.comparison-selectors,
.comparison-values {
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
.comparison-warnings,
.comparison-group {
  overflow-wrap: anywhere;
}
.comparison-direction {
  font-size: 16px;
}
.comparison-metadata,
.comparison-group {
  margin-block: 12px;
  padding: 12px;
  border: 1px solid var(--color-border);
  border-radius: 4px;
}
.comparison-metadata summary,
.comparison-group summary {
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
.comparison-references {
  padding-left: 20px;
  line-height: 1.8;
}
.comparison-references a {
  color: var(--color-primary);
  text-decoration: underline;
}
.comparison-change {
  margin-block: 12px;
  padding-block: 4px;
  border-top: 1px solid var(--color-border);
}
.comparison-change h5 {
  font-size: 14px;
  margin-block: 12px 8px;
}
.comparison-change p {
  margin-block: 6px;
  font-size: 12px;
  line-height: 1.7;
  color: var(--color-text-secondary);
}
.comparison-values {
  margin-top: 12px;
}
.comparison-values > div {
  min-width: 0;
}
.comparison-values strong {
  font-size: 12px;
}
.comparison-values pre {
  max-height: 260px;
  overflow: auto;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  padding: 10px;
  border: 1px solid var(--color-border);
  border-radius: 4px;
  background: var(--color-bg-subtle);
  font-family: inherit;
  font-size: 13px;
  line-height: 1.7;
}
@media (max-width: 600px) {
  .comparison-panel {
    padding: 12px;
  }
  .comparison-selectors,
  .comparison-values {
    grid-template-columns: minmax(0, 1fr);
  }
  .comparison-toolbar label {
    flex-basis: 100%;
  }
}
</style>
