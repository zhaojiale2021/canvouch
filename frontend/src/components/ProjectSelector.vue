<template>
  <el-card class="block" shadow="never" :aria-busy="projectLoading">
    <template #header>
      <div class="card-head">
        <svg
          class="section-icon"
          viewBox="0 0 24 24"
          fill="none"
          aria-hidden="true"
        >
          <path
            d="M4 7.5 12 4l8 3.5v9L12 20l-8-3.5z"
            stroke="currentColor"
            stroke-width="1.8"
            stroke-linejoin="round"
          />
          <path
            d="M4 7.5 12 11l8-3.5M12 11v9"
            stroke="currentColor"
            stroke-width="1.8"
            stroke-linejoin="round"
          />
        </svg>
        <span>选择项目</span>
        <span class="muted"
          >项目配置来自服务端扫描的 projects/ 目录，与 CLI
          共用同一校验口径</span
        >
      </div>
    </template>

    <div class="selector-row">
      <el-select
        :model-value="projectId"
        filterable
        clearable
        :disabled="projectLoading || running"
        :loading="projectLoading"
        placeholder="按分组 / 项目选择"
        class="project-select"
        @update:model-value="$emit('update:projectId', $event)"
      >
        <el-option-group
          v-for="group in projectGroups"
          :key="group.label"
          :label="group.label"
        >
          <el-option
            v-for="projectItem in group.items"
            :key="projectItem.id"
            :label="projectLabel(projectItem)"
            :value="projectItem.id"
          />
        </el-option-group>
      </el-select>
      <el-button
        size="small"
        plain
        class="refresh-btn"
        :loading="projectLoading"
        :disabled="projectLoading || running"
        title="重新扫描 projects/ 目录，新复制进来的项目无需重启服务"
        aria-label="刷新项目列表"
        @click="$emit('refresh')"
      >
        <svg
          class="prompt-icon"
          viewBox="0 0 24 24"
          width="14"
          height="14"
          fill="none"
          aria-hidden="true"
        >
          <path
            d="M20 11a8 8 0 1 0-2.3 6.3M20 5v6h-6"
            stroke="currentColor"
            stroke-width="1.8"
            stroke-linecap="round"
            stroke-linejoin="round"
          />
        </svg>
        刷新
      </el-button>
      <el-button
        size="small"
        plain
        class="prompt-btn"
        @click="promptVisible = true"
      >
        <svg
          class="prompt-icon"
          viewBox="0 0 24 24"
          width="14"
          height="14"
          fill="none"
          aria-hidden="true"
        >
          <rect
            x="8"
            y="8"
            width="11"
            height="12"
            rx="2"
            stroke="currentColor"
            stroke-width="1.7"
          />
          <path
            d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h2"
            stroke="currentColor"
            stroke-width="1.7"
            stroke-linecap="round"
          />
        </svg>
        复制 Agent 生成项目配置提示词
      </el-button>
    </div>
    <p class="agent-hint muted">
      把需求交给 Agent：在 projects/ 下生成 config.json +
      DBC/trace；复制新项目后点击「刷新」或切回本页即可，无需重启服务
    </p>

    <div
      v-if="projectLoading"
      class="empty-projects"
      role="status"
      aria-live="polite"
    >
      <span class="muted">正在加载项目列表…</span>
    </div>
    <div v-else-if="!projects.length && !loadError" class="empty-projects">
      <span class="muted"
        >服务端没有扫描到项目。可复制上方提示词，让 Agent 在 projects/
        下生成项目配置。</span
      >
    </div>

    <el-dialog
      v-model="promptVisible"
      title="项目配置提示词（复制给 Agent）"
      width="760px"
      append-to-body
    >
      <el-input
        :model-value="agentPrompt"
        type="textarea"
        :rows="16"
        readonly
        class="prompt-text mono"
      />
      <template #footer>
        <el-button @click="promptVisible = false">关闭</el-button>
        <el-button type="primary" @click="copyPrompt">复制提示词</el-button>
      </template>
    </el-dialog>

    <div v-if="project" class="project-detail">
      <div class="detail-row">
        <span v-for="item in highlights" :key="item.label" class="detail-item">
          <span class="muted">{{ item.label }}</span>
          <span class="mono">{{ item.value }}</span>
        </span>
      </div>
      <div class="detail-row dbc-row">
        <span class="muted row-label">DBC</span>
        <span class="value-text">{{
          project.dbc_files.join('、') || '无'
        }}</span>
      </div>
      <div v-if="project.sample_traces.length" class="detail-row sample-row">
        <span class="muted row-label">示例 trace</span>
        <div class="sample-list">
          <el-button
            v-for="traceName in project.sample_traces"
            :key="traceName"
            size="small"
            plain
            class="sample-btn"
            :disabled="running"
            @click="$emit('sample', traceName)"
          >
            {{ traceName }}
          </el-button>
        </div>
        <span class="muted">点击直接校验，无需上传</span>
      </div>
    </div>
  </el-card>
</template>

<script setup>
import { ref } from 'vue'
import { ElMessage } from 'element-plus'

defineProps({
  projectId: { type: String, default: '' },
  projects: { type: Array, default: () => [] },
  projectGroups: { type: Array, default: () => [] },
  project: { type: Object, default: null },
  projectLoading: { type: Boolean, default: false },
  highlights: { type: Array, default: () => [] },
  loadError: { type: String, default: '' },
  running: { type: Boolean, default: false },
})

defineEmits(['update:projectId', 'sample', 'refresh'])

const promptVisible = ref(false)

const agentPrompt = `请为下面的 CAN 数据创建 CanVouch 项目配置：

- DBC 文件：<粘贴 DBC 文件路径>
- trace 文件：<粘贴 trace 文件路径>
- DataID 文件（可选）：<粘贴 xlsx / json 路径>

请在 projects/<项目名>/ 下生成 config.json，并把 DBC、trace（以及可选 DataID）放在该项目的 dbc/、trace/ 目录中。要求：
1. 先运行 canvouch inspect 查看 DBC 的保护信号，能用 DBC 注释自动识别的优先用 auto_classify。
2. 按实际布局配置 crc.preset / crc.overrides、range / crc.range_overrides、E2E profile（crc.message_profiles / crc.profiles）、dataid / crc.dataid_lists；不要凭 CRC 宽度猜未知 profile。
3. config.json 里的路径都相对于 config.json，并写清需要人工确认的假设。
4. 用 canvouch validate-config -c <config>、canvouch explain -c <config> 和 canvouch run -c <config> -v（必要时加 --min-signal-coverage 100）验证，汇报最终的运行命令与结果。`

async function copyPrompt() {
  try {
    await navigator.clipboard.writeText(agentPrompt)
    ElMessage.success('已复制提示词，可直接粘贴给 Agent。')
  } catch {
    ElMessage.warning('复制失败，请手动选择提示词文本复制。')
  }
}

function projectLabel(item) {
  return `${item.oem.toUpperCase()} / ${item.model}`
}
</script>

<style scoped>
.selector-row {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.project-select {
  flex: 0 1 440px;
  width: 440px;
  max-width: 100%;
}

.refresh-btn,
.prompt-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: var(--cv-text-soft);
  background: var(--cv-surface-2);
  border-color: var(--cv-border);
}

.refresh-btn:hover:not(.is-disabled),
.prompt-btn:hover {
  color: var(--cv-accent-strong);
  border-color: var(--cv-accent);
  background: var(--cv-accent-soft);
}

.prompt-icon {
  flex: 0 0 auto;
}

.agent-hint {
  margin: 8px 0 0;
}

.prompt-text :deep(.el-textarea__inner) {
  font-size: 12px;
  line-height: 1.7;
  color: var(--cv-text-soft);
}

.empty-projects {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-top: 12px;
  flex-wrap: wrap;
}

.project-detail {
  margin-top: 16px;
  padding-top: 14px;
  border-top: 1px solid var(--cv-border);
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.detail-row {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 12px;
  font-size: 12px;
  align-items: center;
  overflow-wrap: anywhere;
}

.detail-item {
  display: inline-flex;
  gap: 8px;
  align-items: baseline;
  padding: 5px 10px;
  border: 1px solid var(--cv-border);
  border-radius: var(--cv-radius-sm);
  background: var(--cv-surface-2);
}

.detail-item .muted {
  font-size: 11px;
}

.detail-item .mono {
  color: var(--cv-text-soft);
  font-size: 12px;
  overflow-wrap: anywhere;
}

.row-label {
  flex: 0 0 68px;
  width: 68px;
}

.value-text {
  color: var(--cv-text-soft);
  overflow-wrap: anywhere;
}

.sample-list {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.sample-btn {
  font-family: var(--font-mono);
  font-size: 12px;
  color: var(--cv-text-soft);
  background: var(--cv-surface-2);
  border-color: var(--cv-border);
}

.sample-btn:hover:not(.is-disabled) {
  color: var(--cv-accent-strong);
  border-color: var(--cv-accent);
  background: var(--cv-accent-soft);
}

@media (max-width: 720px) {
  .card-head {
    align-items: flex-start;
  }

  .card-head .muted {
    width: 100%;
    margin-left: 0;
  }

  .project-select {
    width: 100%;
    flex-basis: 100%;
  }

  .empty-projects {
    align-items: flex-start;
    flex-direction: column;
  }

  .row-label {
    flex-basis: 100%;
    width: 100%;
  }
}
</style>
