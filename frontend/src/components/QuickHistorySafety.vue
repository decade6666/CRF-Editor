<script setup>
import { toRef } from 'vue';
import { useQuickHistorySafety } from '../composables/useQuickHistorySafety.js';
import { describeSafetyFacts } from '../composables/quickHistorySafety.js';

const props = defineProps({
  active: { type: Boolean, default: true },
});
const emit = defineEmits(['access-lost']);
const {
  view,
  loading,
  error,
  editing,
  form,
  saving,
  saveError,
  saveUnknown,
  serverView,
  rereading,
  confirmed,
  needsConfirmation,
  draft,
  saveBlocked,
  load,
  openEditor,
  editField,
  setConfirmed,
  save,
  rereadServer,
  closeEditor,
} = useQuickHistorySafety(toRef(props, 'active'), () => emit('access-lost'));
defineExpose({ load });
</script>

<template>
  <section class="quick-safety" aria-labelledby="quick-safety-title">
    <div class="quick-safety-header">
      <h3 id="quick-safety-title">安全预算（全局，字节）</h3>
      <el-button :disabled="loading || saving" :loading="loading" @click="load">{{
        view ? '重新读取安全预算' : '读取安全预算'
      }}</el-button>
    </div>
    <p class="quick-note">
      未配置时，自动快照、自动清理与新的恢复都会暂停；预算为 0
      不会被视为“无限”。这里只保存服务器数据库中的两项预算，不修改保留策略。
    </p>
    <el-alert v-if="error" type="warning" :title="error" :closable="false" class="quick-message" />
    <ul v-if="view" class="quick-facts" aria-live="polite">
      <li v-for="line in describeSafetyFacts(view)" :key="line">{{ line }}</li>
    </ul>
    <template v-if="view">
      <el-button v-if="!editing" :disabled="view.accounting_state !== 'valid' || saving" @click="openEditor"
        >编辑安全预算</el-button
      >
      <section v-if="editing && form" class="quick-safety-editor" aria-labelledby="quick-safety-editor-title">
        <h4 id="quick-safety-editor-title">编辑安全预算</h4>
        <p class="quick-note">
          两项预算都必须是 1 到 9,007,199,254,740,991
          的正整数。保存后在下一次的自动检查与恢复中生效；多个管理员同时保存时以最后一次保存为准。
        </p>
        <el-form label-position="top" :disabled="saving" @submit.prevent>
          <el-form-item label="定时快照预算（字节）">
            <el-input
              :model-value="form.scheduledLimit"
              inputmode="numeric"
              data-test="quick-safety-scheduled"
              aria-label="定时快照预算（字节）"
              @update:model-value="(value) => editField('scheduledLimit', value)"
            />
          </el-form-item>
          <el-form-item label="保护快照预算（字节，含恢复前保护）">
            <el-input
              :model-value="form.protectionLimit"
              inputmode="numeric"
              data-test="quick-safety-protection"
              aria-label="保护快照预算（字节）"
              @update:model-value="(value) => editField('protectionLimit', value)"
            />
          </el-form-item>
        </el-form>
        <ul v-if="draft.errors.length" class="quick-errors" role="alert">
          <li v-for="message in draft.errors" :key="message">{{ message }}</li>
        </ul>
        <el-alert
          v-if="needsConfirmation"
          type="warning"
          :closable="false"
          class="quick-message"
          title="提交的预算低于当前用量，保存后会让自动快照或新的恢复暂停。"
        >
          <el-checkbox :model-value="confirmed" data-test="quick-safety-confirm" @update:model-value="setConfirmed"
            >我确认按这些预算暂停新的自动快照/恢复</el-checkbox
          >
        </el-alert>
        <p v-if="saveError" class="quick-errors" role="alert">{{ saveError }}</p>
        <template v-if="saveUnknown">
          <p class="quick-unknown" role="status">
            此前的保存结果未确认：服务器没有给出可确认一致的结果，预算可能已保存，也可能未保存。页面不会自动重发；请核对下方服务器当前读取到的预算。
          </p>
          <section class="quick-server-view" aria-label="服务器当前读取到的预算">
            <p v-if="rereading">读取中…</p>
            <template v-else-if="serverView">
              <p>服务器当前读取到的预算（只读，载荷可能已保存也可能未保存）：</p>
              <ul class="quick-facts quick-server-facts">
                <li v-for="line in describeSafetyFacts(serverView)" :key="`server-${line}`">{{ line }}</li>
              </ul>
            </template>
            <p v-else>未能读取服务器当前预算。</p>
            <el-button :disabled="rereading || saving" @click="rereadServer">重新读取服务器预算</el-button>
          </section>
        </template>
        <div class="quick-actions">
          <el-button :disabled="saving" @click="closeEditor">取消编辑</el-button>
          <el-button type="primary" :disabled="saveBlocked" :loading="saving" @click="save">保存安全预算</el-button>
        </div>
      </section>
    </template>
  </section>
</template>

<style scoped>
.quick-safety {
  margin-block: 16px;
  padding: 16px;
  border: 1px solid var(--color-border);
  border-radius: 8px;
  background: var(--color-bg-card);
}
.quick-safety-header {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
}
.quick-safety-header h3 {
  margin: 0 auto 0 0;
  font-size: 16px;
}
.quick-safety h4 {
  margin-block: 12px 6px;
}
.quick-note,
.quick-subtle {
  color: var(--color-text-secondary);
  line-height: 1.6;
}
.quick-facts {
  margin-block: 12px;
  padding-left: 20px;
  line-height: 1.8;
}
.quick-message {
  margin-block: 12px;
}
.quick-safety-editor,
.quick-server-view {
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
@media (max-width: 600px) {
  .quick-safety {
    padding: 12px;
  }
}
</style>
