<script setup>
import { computed, toRef } from 'vue';
import {
  RECOVERY_PHASE_LABELS,
  RECOVERY_SET_LIMIT,
  recoveryReasonText,
  useSystemRecovery,
} from '../composables/useSystemRecovery.js';
import { formatBytes } from '../composables/byteSize.js';

const props = defineProps({
  active: { type: Boolean, default: true },
});
const emit = defineEmits(['access-lost']);
const {
  expanded,
  loading,
  error,
  capability,
  targets,
  setsTotal,
  requests,
  targetKey,
  username,
  password,
  preview,
  previewBusy,
  acknowledged,
  confirmBusy,
  outcome,
  outcomeText,
  locked,
  canPreview,
  toggle,
  load,
  requestPreview,
  cancelPreview,
  confirmRestore,
  copyRequestId,
} = useSystemRecovery(toRef(props, 'active'), () => emit('access-lost'));

const KIND_LABELS = { full_set: '完整备份', protection: '回档前保护' };
const reasonText = computed(() => recoveryReasonText(capability.value?.reason));
// 保留已满时提示下一次回档会自动删除较早的一份。
const full = computed(
  () =>
    typeof capability.value?.retained_pairs === 'number' &&
    capability.value.retained_pairs >= capability.value.retained_pairs_limit,
);
const victimTime = computed(() => preview.value?.impact.replaced_protection?.created_at || '');
const REMOVED_PHASES = new Set(['completed', 'rolled_back']);
const protectionRemoved = (row) => row.protection_removed === true && REMOVED_PHASES.has(row.phase);
</script>

<template>
  <section class="system-recovery" aria-labelledby="system-recovery-title">
    <div class="system-recovery-header">
      <h3 id="system-recovery-title">系统回档（全局）</h3>
      <el-button :aria-expanded="expanded ? 'true' : 'false'" aria-controls="system-recovery-body" @click="toggle">{{
        expanded ? '收起系统回档' : '展开系统回档'
      }}</el-button>
    </div>
    <p class="system-recovery-note">把整个系统退回到某次完整备份的状态，会影响所有用户和所有项目。</p>
    <div v-if="outcome" class="system-recovery-outcome" role="status">
      <p>本次回档：{{ outcomeText }}</p>
      <p v-if="outcome.refusal">确认请求被拒绝：{{ outcome.refusal.reason }}。可点击“刷新回档状态”再次查询。</p>
      <p>
        请求编号：<code>{{ outcome.requestId }}</code>
        <el-button link type="primary" @click="copyRequestId">复制编号</el-button>
      </p>
    </div>
    <div v-if="expanded" id="system-recovery-body" v-loading="loading">
      <el-alert v-if="error" type="warning" :title="error" :closable="false" />
      <el-button :disabled="loading" @click="load(true)">刷新回档状态</el-button>
      <template v-if="capability">
        <p v-if="capability.retained_pairs !== null">
          已保留的回档前保护：{{ capability.retained_pairs }} / {{ capability.retained_pairs_limit
          }}<template v-if="full">（已满，下次回档会自动删除较早的一份）</template>
        </p>
        <el-alert v-if="!capability.available" type="warning" :title="reasonText" :closable="false" />
        <el-form v-else label-position="top" :disabled="previewBusy || locked" @submit.prevent>
          <el-form-item label="回档到">
            <el-select v-model="targetKey" placeholder="选择备份" aria-label="回档到" data-test="recovery-target">
              <el-option
                v-for="item in targets"
                :key="`${item.kind}:${item.id}`"
                :value="`${item.kind}:${item.id}`"
                :label="`${KIND_LABELS[item.kind]} · ${item.time}`"
              />
            </el-select>
          </el-form-item>
          <p v-if="setsTotal > RECOVERY_SET_LIMIT" class="system-recovery-note">
            只列出最近 {{ RECOVERY_SET_LIMIT }} 组完整备份，共 {{ setsTotal }} 组。
          </p>
          <p class="system-recovery-note">
            请输入该备份里的一个管理员账号和当时的密码，用来确认回档后仍有人能登录。密码只用于这次检查，不会保存。
          </p>
          <el-form-item label="备份时期的管理员账号">
            <el-input v-model="username" autocomplete="off" aria-label="备份时期的管理员账号" />
          </el-form-item>
          <el-form-item label="当时的密码">
            <el-input
              v-model="password"
              type="password"
              autocomplete="new-password"
              aria-label="当时的密码"
              @keyup.enter="requestPreview"
            />
          </el-form-item>
          <el-button type="primary" :disabled="!canPreview" :loading="previewBusy" @click="requestPreview"
            >检查并预览影响</el-button
          >
        </el-form>
        <section v-if="preview" class="system-recovery-preview" aria-labelledby="system-recovery-preview-title">
          <h4 id="system-recovery-preview-title">回档影响</h4>
          <ul>
            <li>所有用户、密码、权限、项目和受管文件都回到备份时的状态，之后的改动不再显示。</li>
            <li>备份之后删除或降权的账号、以及改过的旧密码都会重新生效，回档后请立即检查管理员账号和已停用账号。</li>
            <li>备份里有 {{ preview.impact.project_count }} 个项目（含回收站）。</li>
            <li>回档期间系统停止服务，未保存的内容会丢失。</li>
            <li>
              开始前最多等 3 分钟让进行中的请求结束，请避开下载大备份的时候。如有请求已进行超过 1
              分钟，回档会直接中止，不影响服务，请稍后再试。如果在切换前中止（如等待超时或后续检查失败），数据不变，但可能需要重启应用才能恢复服务。
            </li>
            <li>
              所有人需要重新登录。请用备份时期的账号“{{ preview.login_username }}”登录；Agent 授权全部失效，需重新发放。
            </li>
            <li>开始前会自动保存当前状态。即使回档失败并退回，所有人也要重新登录。</li>
            <li>
              备份数据库 {{ formatBytes(preview.impact.database_bytes) }}。空间最紧张的磁盘现在可用
              {{ formatBytes(preview.impact.free_bytes) }}，这次回档需要至少有
              {{ formatBytes(preview.impact.required_bytes) }} 可用；开始前会再次检查空间。<template v-if="victimTime"
                >较早的保护在回档结束后才删除，不会提前腾出空间；空间不足时会拒绝回档。</template
              >
            </li>
            <li>
              最多保留 {{ preview.impact.retained_pairs_limit }} 份回档前保护（现在
              {{ preview.impact.retained_pairs }}
              份）。回档完成，或失败并退回后，都会新增一份；切换前中止不会新增，也不会删除较早的保护。
            </li>
            <li v-if="victimTime">
              保护已满：这次回档完成，或失败并退回后，会自动删除
              {{ victimTime }}（UTC）的回档前保护，删除后不能再回到那个状态。
              <template v-if="preview.target_kind === 'protection'">您这次选择的保护不会被删除。</template>
            </li>
            <li v-if="preview.impact.quick_history_paused">
              该备份的快速记录容量上限未设置或已用满，回档后自动快照会暂停。
            </li>
            <li v-if="preview.impact.quick_restore_paused">
              该备份的恢复前保护容量未设置或已用满，回档后暂时不能恢复单个项目。
            </li>
            <li>
              如果设置了保留天数，回档后的自动快照按当前日期计算。下次清理可能删除过期快照，但会保留每个项目最新的一份和有效恢复预览正在使用的快照。
            </li>
            <li v-if="preview.impact.recycle_cleanup_enabled">
              回收站自动清理已开启。备份里的回收站项目按当时的删除时间计算，回档后可能很快被彻底删除；需要保留请先关闭自动清理。
            </li>
            <li>以后重启应用时，内置管理员账号仍会按服务器配置自动检查和修复。</li>
            <li>备份库、服务器配置和密钥不变。</li>
          </ul>
          <p>预览有效期至 {{ preview.expires_at }}（UTC）。</p>
          <el-checkbox v-model="acknowledged">我已了解以上影响，并已通知其他用户</el-checkbox>
          <div class="system-recovery-actions">
            <el-button :disabled="confirmBusy" @click="cancelPreview">取消</el-button>
            <el-button type="danger" :disabled="!acknowledged || locked" @click="confirmRestore"
              >回档整个系统</el-button
            >
          </div>
        </section>
        <h4>回档记录</h4>
        <el-table :data="requests" empty-text="暂无回档记录">
          <el-table-column prop="created_at" label="时间（UTC）" min-width="180" />
          <el-table-column prop="actor_username" label="操作人" min-width="100" />
          <el-table-column label="来源" min-width="100">
            <template #default="{ row }">{{ KIND_LABELS[row.target_kind] }}</template>
          </el-table-column>
          <el-table-column label="结果" min-width="240">
            <template #default="{ row }"
              >{{ RECOVERY_PHASE_LABELS[row.phase]
              }}<template v-if="protectionRemoved(row)">（回档前保护已自动删除）</template></template
            >
          </el-table-column>
          <el-table-column prop="request_id" label="请求编号" min-width="260" />
        </el-table>
      </template>
    </div>
  </section>
</template>

<style scoped>
.system-recovery {
  margin-block: 16px;
  padding: 16px;
  border: 1px solid var(--color-border);
  border-radius: 8px;
  background: var(--color-bg-card);
  overflow-wrap: anywhere;
}
.system-recovery-header,
.system-recovery-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
}
.system-recovery-header h3 {
  margin: 0 auto 0 0;
  font-size: 16px;
}
.system-recovery-note {
  color: var(--color-text-secondary);
  line-height: 1.6;
}
.system-recovery-outcome,
.system-recovery-preview {
  margin-block: 12px;
  padding: 12px;
  border: 1px solid var(--color-border);
  border-radius: 4px;
  line-height: 1.7;
}
.system-recovery-actions {
  margin-top: 12px;
}
#system-recovery-body {
  display: flex;
  flex-direction: column;
  align-items: stretch;
  gap: 12px;
  margin-top: 12px;
}
#system-recovery-body > .el-button {
  align-self: flex-start;
}
.system-recovery-preview {
  margin-block: 0;
}
.system-recovery-preview ul {
  margin-block: 8px;
  padding-left: 20px;
}
.system-recovery .el-form .system-recovery-note {
  margin-bottom: 12px;
}
.system-recovery-actions .el-button {
  margin-left: 0;
}
@media (max-width: 600px) {
  .system-recovery {
    padding: 12px;
  }
}
</style>
