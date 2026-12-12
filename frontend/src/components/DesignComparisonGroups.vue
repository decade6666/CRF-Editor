<script setup>
import { COMPARISON_CATEGORIES, formatComparisonValue } from '../composables/useDesignBaselineComparison.js';

// 差异分组明细（comparisonGroups 的结果）：留档比较与恢复预览共用。
// 锚点按实例前缀生成，两处同时显示时“引用共享明细”只跳到本实例内的明细。
defineProps({
  groups: { type: Array, required: true },
  anchorPrefix: { type: String, required: true },
  open: { type: Boolean, default: false },
});

const operations = { added: '新增', removed: '移除', changed: '属性变化', moved: '移动' };
const categoryLabels = Object.fromEntries(COMPARISON_CATEGORIES);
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
</script>

<template>
  <details v-for="group in groups" :key="group.key" :open="open" class="comparison-group">
    <summary>{{ group.label }} · {{ group.changes.length + group.references.length }} 项相关差异</summary>
    <p v-if="!group.changes.length && !group.references.length" class="comparison-note">当前范围无差异。</p>
    <ul v-if="group.references.length" class="comparison-references">
      <li v-for="change in group.references" :key="change.id">
        <a :href="`#${anchorPrefix}-${change.id}`" data-test="comparison-reference"
          >引用共享明细：{{ change.label }} · {{ change.attribute_label }}</a
        >
      </li>
    </ul>
    <article
      v-for="change in group.changes"
      :id="`${anchorPrefix}-${change.id}`"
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
          <pre tabindex="0" aria-label="起点值">{{ formatComparisonValue(change.before, change.before_present) }}</pre>
        </div>
        <div>
          <strong>终点值</strong>
          <pre tabindex="0" aria-label="终点值">{{ formatComparisonValue(change.after, change.after_present) }}</pre>
        </div>
      </div>
    </article>
  </details>
</template>

<style scoped>
.comparison-group {
  overflow-wrap: anywhere;
  margin-block: 12px;
  padding: 12px;
  border: 1px solid var(--color-border);
  border-radius: 4px;
}
.comparison-group summary {
  cursor: pointer;
  line-height: 1.6;
}
.comparison-note {
  color: var(--color-text-secondary);
  line-height: 1.6;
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
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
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
  .comparison-values {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
