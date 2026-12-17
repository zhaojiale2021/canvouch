<template>
  <el-card class="block" shadow="never" :aria-busy="projectLoading">
    <template #header>
      <div class="card-head">
        <span class="step">1</span>
        <span>选择项目</span>
        <span class="muted"
          >项目配置来自服务端扫描的 projects/ 目录，与 CLI
          共用同一校验口径</span
        >
      </div>
    </template>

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
        >服务端没有扫描到项目。可复制下方提示词，让 Agent 在 projects/
        下生成项目配置。</span
      >
    </div>

    <div class="agent-prompt-row">
      <el-button size="small" plain @click="promptVisible = true">
        复制 Agent 生成项目配置提示词
      </el-button>
      <span class="muted"
        >把需求交给 Agent：在 projects/ 下生成 config.json + DBC/trace</span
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
      <div class="detail-row muted">
        DBC：{{ project.dbc_files.join('、') || '无' }}
      </div>
      <div v-if="project.sample_traces.length" class="detail-row">
        <span class="muted">仓库内示例 trace：</span>
        <el-button
          v-for="traceName in project.sample_traces"
          :key="traceName"
          size="small"
          link
          type="primary"
          :disabled="running"
          @click="$emit('sample', traceName)"
        >
          {{ traceName }}
        </el-button>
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

defineEmits(['update:projectId', 'sample'])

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
.card-head {
  display: flex;
  align-items: center;
  gap: 10px;
}
.card-head .muted {
  margin-left: auto;
}
.step {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 20px;
  height: 20px;
  border-radius: 50%;
  font-size: 12px;
  background: var(--el-color-primary);
  color: #fff;
}
.project-select {
  width: 420px;
  max-width: 100%;
  margin-top: 8px;
}
.agent-prompt-row {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  margin-top: 12px;
}
.prompt-text {
  width: 100%;
}
.empty-projects {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-top: 12px;
  flex-wrap: wrap;
}
.project-detail {
  margin-top: 14px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.detail-row {
  display: flex;
  flex-wrap: wrap;
  gap: 18px;
  font-size: 12px;
  align-items: baseline;
  overflow-wrap: anywhere;
}
.detail-item {
  display: inline-flex;
  gap: 6px;
  align-items: baseline;
}
@media (max-width: 720px) {
  .card-head {
    align-items: flex-start;
    flex-wrap: wrap;
  }
  .card-head .muted {
    width: 100%;
    margin-left: 30px;
  }
  .project-select {
    width: 100%;
  }
  .empty-projects {
    align-items: flex-start;
    flex-direction: column;
  }
}
</style>
