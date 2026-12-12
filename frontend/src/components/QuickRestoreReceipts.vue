<script setup>
import { computed, toRef } from 'vue';
import { useQuickRestoreReceipts } from '../composables/useQuickRestoreReceipts.js';
import { shortDigest, shortRevision } from '../composables/quickHistoryLabels.js';
import { HISTORY_ORIGIN_LABELS } from '../composables/useDesignBaselineComparison.js';

const props = defineProps({
  projectId: { type: Number, required: true },
  active: { type: Boolean, default: true },
  // 宿主当前历史页的记录：回执指向的记录在这一页时才提供查看入口，不为查找记录另发请求。
  rows: { type: Array, default: () => [] },
});
const emit = defineEmits(['access-lost', 'show-record']);
const { items, total, page, loaded, nextBefore, loading, error, refresh, older, newer, reload } =
  useQuickRestoreReceipts({ projectId: toRef(props, 'projectId'), active: toRef(props, 'active') }, () =>
    emit('access-lost'),
  );
// 宿主在本页的恢复有结果时调用（C6 S4c-2b）。
defineExpose({ reload });
const rowOf = (id) => props.rows.find((row) => row.id === id);
// 回执指向的记录在宿主当前历史页时才可打开。请求编号只在「项目 + 管理员」内唯一，列表按位置区分条目。
const links = computed(() =>
  items.value.map((item) => ({ target: rowOf(item.target.id), protection: rowOf(item.protection.id) })),
);
</script>

<template>
  <section class="restore-receipts" aria-labelledby="restore-receipts-title">
    <div class="receipts-header">
      <h3 id="restore-receipts-title">恢复回执（当前项目）</h3>
      <el-button :disabled="loading" :loading="loading" @click="refresh">{{
        loaded ? '刷新恢复回执' : '读取恢复回执'
      }}</el-button>
    </div>
    <p class="receipts-note">
      每次恢复提交时，服务器都会同时保存一条回执，与本页是否打开无关；列表按提交先后由新到旧排列。回执只记录提交时间、执行管理员、编号、校验值和数量，不含设计内容。失效的提案是恢复时该项目全部待审批或已批准、尚未应用的
      Agent 共享定义变更提案（含未过期的），在 Agent 授权中显示为已拒绝。
    </p>
    <el-alert v-if="error" type="warning" :title="error" :closable="false" class="receipts-message" />
    <template v-if="loaded">
      <p data-test="restore-receipts-summary" aria-live="polite">共 {{ total }} 条回执 · 第 {{ page }} 页</p>
      <p v-if="!items.length">无恢复回执记录</p>
      <ol v-else class="receipt-list">
        <li v-for="(item, index) in items" :key="index" data-test="restore-receipt">
          <div>提交时间（UTC）：{{ item.committed_at }}</div>
          <div>执行管理员：{{ item.actor_username }}</div>
          <div>
            恢复目标：{{ HISTORY_ORIGIN_LABELS[item.target.origin] }}快照 · 设计校验值
            {{ shortDigest(item.target.content_hash) }}
            <el-button
              v-if="links[index].target"
              link
              type="primary"
              :aria-label="`查看目标记录 #${links[index].target.capture_seq}`"
              @click="emit('show-record', links[index].target)"
              >查看目标记录</el-button
            >
            <span v-else>（不在当前历史页；可能在其他页，也可能已被删除）</span>
          </div>
          <div>
            恢复前保护快照：{{ item.protection.retained ? '已保留' : '已删除（回执仍保留）' }}
            <template v-if="item.protection.retained">
              <el-button
                v-if="links[index].protection"
                link
                type="primary"
                :aria-label="`查看保护快照 #${links[index].protection.capture_seq}`"
                @click="emit('show-record', links[index].protection)"
                >查看保护快照</el-button
              >
              <span v-else>（不在当前历史页）</span>
            </template>
          </div>
          <div>失效的 Agent 共享定义变更提案：{{ item.retired_proposals }} 条</div>
          <div>
            恢复后版本：<code :title="item.resulting_revision">{{ shortRevision(item.resulting_revision) }}</code>
          </div>
          <div>
            请求编号：<code>{{ item.request_id }}</code>
          </div>
        </li>
      </ol>
      <div v-if="page > 1 || nextBefore !== null" class="receipts-pager">
        <el-button :disabled="loading || page === 1" @click="newer">较新的回执</el-button>
        <el-button :disabled="loading || nextBefore === null" @click="older">较早的回执</el-button>
      </div>
    </template>
  </section>
</template>

<style scoped>
.restore-receipts {
  margin-block: 20px;
  padding: 16px;
  border: 1px solid var(--color-border);
  border-radius: 8px;
  background: var(--color-bg-card);
  overflow-wrap: anywhere;
}
.receipts-header {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
}
.receipts-header h3 {
  margin: 0 auto 0 0;
  font-size: 16px;
}
.receipts-note {
  color: var(--color-text-secondary);
  line-height: 1.6;
}
.receipts-message {
  margin-block: 12px;
}
.receipt-list {
  margin: 12px 0 0;
  padding-left: 20px;
  line-height: 1.8;
}
.receipt-list li + li {
  margin-top: 12px;
}
.receipts-pager {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 12px;
}
.receipts-pager .el-button {
  margin-left: 0;
}
@media (max-width: 600px) {
  .restore-receipts {
    padding: 12px;
  }
}
</style>
