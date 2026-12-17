<template>
  <div class="page">
    <header class="topbar">
      <div class="brand">
        <img class="brand-logo" :src="logoUrl" alt="" width="32" height="32" />
        <div class="brand-copy">
          <h1>CanVouch</h1>
          <span class="subtitle"
            >DBC 感知的 CRC / Rolling Counter / E2E 保护校验（网页版）</span
          >
        </div>
      </div>
      <VersionPanel />
    </header>

    <main class="content">
      <el-tabs v-model="activeTab" class="main-tabs">
        <el-tab-pane label="项目校验" name="verify">
          <el-alert
            v-if="loadError"
            type="error"
            :closable="false"
            class="block"
            :title="`项目列表加载失败：${loadError}`"
          >
            <el-button
              size="small"
              :loading="projectLoading"
              :disabled="projectLoading || running"
              @click="loadProjects"
            >
              重试项目列表
            </el-button>
          </el-alert>

          <el-alert
            v-if="limitsError"
            type="warning"
            :closable="false"
            class="block preline"
            :title="limitsError"
          />

          <!-- 1. 项目 / DBC -->
          <ProjectSelector
            v-model:project-id="projectId"
            class="block"
            :projects="projects"
            :project-groups="projectGroups"
            :project="project"
            :project-loading="projectLoading"
            :highlights="highlights"
            :load-error="loadError"
            :running="running"
            @sample="runSample"
          />

          <!-- 2. trace -->
          <el-card class="block" shadow="never">
            <template #header>
              <div class="card-head">
                <span class="step">2</span>
                <span>上传 trace</span>
                <span class="muted"
                  >BLF / ASC / MF4 / MDF / TRC / CSV，上限
                  {{ limits.maxUploadMb ?? '…' }}MB</span
                >
              </div>
            </template>
            <el-upload
              drag
              action="#"
              accept=".blf,.asc,.mf4,.mdf,.trc,.csv,.log,.db"
              :auto-upload="false"
              :disabled="running"
              :limit="1"
              :on-change="onFileChange"
              :on-remove="onFileRemove"
              :on-exceed="onFileExceed"
              :file-list="fileList"
            >
              <div class="upload-text">
                把 trace 文件拖到这里，或<em>点击选择</em>
              </div>
              <template #tip>
                <div class="muted">
                  文件只用于本次校验：服务端跑完即删除，仅保留生成的报告。
                  <template v-if="limits.maxRequestMb"
                    >单次请求总大小上限 {{ limits.maxRequestMb }}MB。</template
                  >
                </div>
              </template>
            </el-upload>
          </el-card>

          <!-- 3. 算法与校验选项 -->
          <el-card class="block" shadow="never">
            <template #header>
              <div class="card-head">
                <span class="step">3</span>
                <span>校验选项</span>
              </div>
            </template>

            <div class="options">
              <div class="option">
                <span class="option-label">帧数上限</span>
                <el-radio-group
                  v-model="frameMode"
                  size="small"
                  :disabled="running"
                >
                  <el-radio-button value="config"
                    >配置默认{{ frameDefaultLabel }}</el-radio-button
                  >
                  <el-radio-button value="unlimited">不限</el-radio-button>
                  <el-radio-button value="custom">自定义</el-radio-button>
                </el-radio-group>
                <el-input-number
                  v-if="frameMode === 'custom'"
                  v-model="customFrames"
                  :min="1"
                  :max="100000000"
                  :step="1000"
                  size="small"
                  :disabled="running"
                  controls-position="right"
                />
                <span
                  v-if="frameMode === 'unlimited' && !onlyFailures"
                  class="muted"
                >
                  大 trace 报告会在单个 HTML 内分页加载，不截断数据。
                </span>
              </div>
              <div class="option">
                <span class="option-label">HTML 报告</span>
                <el-switch
                  v-model="onlyFailures"
                  size="small"
                  :disabled="running"
                  active-text="只写失败帧"
                />
              </div>
            </div>

            <div class="run-bar">
              <el-button
                type="primary"
                size="large"
                :loading="running"
                :disabled="!runnable"
                @click="run"
              >
                {{ runButtonText }}
              </el-button>
              <span v-if="!runnable && !running" class="muted">{{
                prerequisite
              }}</span>
              <span v-else-if="running" class="muted">{{ runningHint }}</span>
              <el-button
                v-if="running"
                size="large"
                :loading="cancelling"
                :disabled="cancelling"
                @click="cancelVerification"
              >
                {{ cancelling ? '正在取消…' : '取消校验' }}
              </el-button>
            </div>
          </el-card>

          <div
            v-if="jobStatus"
            class="job-status block"
            role="status"
            aria-live="polite"
            aria-atomic="true"
          >
            <span>{{ jobStatusText }}</span>
            <span v-if="uploadProgress !== null" class="mono">
              上传 {{ uploadProgress }}%
            </span>
            <span v-else-if="processedFrames !== null" class="mono">
              已处理 {{ processedFrames }} 帧
            </span>
          </div>

          <el-alert
            v-if="runError"
            type="error"
            :closable="true"
            class="block preline"
            :title="runError"
            @close="runError = ''"
          />

          <el-card
            v-if="result"
            id="result-panel"
            ref="resultPanel"
            class="block"
            shadow="never"
            tabindex="-1"
            aria-live="polite"
          >
            <template #header>
              <div class="card-head">
                <span class="step">4</span>
                <span>校验结果</span>
                <span class="muted mono">
                  {{ result.trace_name }} ·
                  {{ result.project_id }}
                </span>
              </div>
            </template>
            <ResultPanel :result="result" />
          </el-card>

          <HistoryPanel class="block" :refresh-key="result?.run_id || ''" />
        </el-tab-pane>

        <el-tab-pane label="E2E 实验室" name="e2e" lazy>
          <E2eLab />
        </el-tab-pane>
      </el-tabs>
    </main>
  </div>
</template>

<script setup>
import { computed, nextTick, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import logoUrl from './assets/canvouch-logo.svg'
import VersionPanel from './components/VersionPanel.vue'
import ResultPanel from './components/ResultPanel.vue'
import HistoryPanel from './components/HistoryPanel.vue'
import E2eLab from './components/E2eLab.vue'
import ProjectSelector from './components/ProjectSelector.vue'
import { fetchLimits, verifySample, verifyTrace } from './api.js'
import { canRun } from './projects.js'
import { useProjects } from './composables/useProjects.js'
import { useUploads } from './composables/useUploads.js'
import { useVerificationJob } from './composables/useVerificationJob.js'

const activeTab = ref('verify')

// 限额由 /api/limits 单源下发;加载完成前为 null(页面显示省略号,不做客户端拦截,
// 服务端仍然按真实上限拒绝)。
const limits = reactive({
  maxUploadMb: null,
  maxRequestMb: null,
})
const limitsError = ref('')

const frameMode = ref('config')
const customFrames = ref(null)
const onlyFailures = ref(false)
const resultPanel = ref(null)

const {
  running,
  jobStatus,
  jobStatusText,
  processedFrames,
  uploadProgress,
  currentJobId,
  cancelling,
  runError,
  result,
  executeVerification,
  cancelVerification,
} = useVerificationJob({ onResult: showResult })

const {
  projects,
  projectId,
  projectLoading,
  loadError,
  projectGroups,
  project,
  highlights,
  configMaxFrames,
  loadProjects,
} = useProjects({ isRunning: () => running.value })

const { fileList, selectedFile, onFileChange, onFileRemove, onFileExceed } =
  useUploads({ limits })

const frameDefaultLabel = computed(() =>
  configMaxFrames.value ? `（${configMaxFrames.value}）` : '（不限）',
)

const runnable = computed(() =>
  canRun({
    projectId: projectId.value,
    file: selectedFile.value,
    running: running.value || projectLoading.value,
  }),
)

const prerequisite = computed(() => {
  if (projectLoading.value) return '正在加载项目列表。'
  if (!projectId.value) return '请先选择项目。'
  if (!selectedFile.value) return '请先上传 trace 文件。'
  return ''
})

const runButtonText = computed(() => {
  if (!running.value) return '开始校验'
  if (uploadProgress.value !== null) return `上传中 ${uploadProgress.value}%`
  return '校验中…'
})

const runningHint = computed(() =>
  uploadProgress.value !== null
    ? '正在上传文件，可随时取消。'
    : '后台任务运行中，可随时取消。',
)

function maxFramesPayload() {
  if (frameMode.value === 'unlimited') return 0
  if (frameMode.value === 'custom') return customFrames.value || null
  return null
}

function reportMessage(payload) {
  const report = payload.reports?.[0]
  if (!report) return
  if (report.check_total === 0) {
    ElMessage.warning(
      '没有执行任何校验：DBC 里没有匹配到保护信号，或没有配置 CRC 算法。',
    )
  } else if (report.check_fail === 0) {
    ElMessage.success(`全部通过：${report.check_total} 项校验`)
  } else {
    ElMessage.warning(`发现 ${report.check_fail} 项失败（按逐帧采样计数）`)
  }
}

function showResult(payload) {
  reportMessage(payload)
  nextTick(() => {
    resultPanel.value?.$el?.focus?.()
    resultPanel.value?.$el?.scrollIntoView?.({
      behavior: 'smooth',
      block: 'start',
    })
  })
}

function run() {
  return executeVerification(({ onProgress, signal }) =>
    verifyTrace({
      projectId: projectId.value,
      file: selectedFile.value,
      maxFrames: maxFramesPayload(),
      onlyFailures: onlyFailures.value,
      onProgress,
      signal,
    }),
  )
}

function runSample(traceName) {
  return executeVerification(({ onProgress, signal }) =>
    verifySample({
      projectId: projectId.value,
      traceName,
      maxFrames: maxFramesPayload(),
      onlyFailures: onlyFailures.value,
      onProgress,
      signal,
    }),
  )
}

async function loadLimits() {
  try {
    const data = await fetchLimits()
    if (Number.isFinite(data.max_upload_mb))
      limits.maxUploadMb = data.max_upload_mb
    if (Number.isFinite(data.max_request_mb))
      limits.maxRequestMb = data.max_request_mb
    limitsError.value = ''
  } catch (err) {
    // 上限拿不到时不做客户端拦截,服务端仍会兜底;页面如实提示。
    limitsError.value = `无法读取服务端上限（服务端仍会校验）：${err.message}`
  }
}

// Exposed for the component test that asserts a lost job is cleared.
defineExpose({ currentJobId })

onMounted(() => {
  loadProjects()
  loadLimits()
})
</script>

<style scoped>
.page {
  min-height: 100vh;
}
.topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 14px 24px;
  border-bottom: 1px solid var(--el-border-color);
  background: var(--el-bg-color-overlay);
}
.brand {
  display: flex;
  align-items: center;
  gap: 10px;
}
.brand-logo {
  display: block;
  width: 32px;
  height: 32px;
  flex: 0 0 auto;
  border-radius: 8px;
  box-shadow: 0 2px 8px rgba(37, 99, 235, 0.35);
}
.brand-copy {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 4px 12px;
}
.brand h1 {
  margin: 0;
  font-size: 18px;
  line-height: 1.2;
}
.subtitle {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
.content {
  max-width: 1180px;
  margin: 0 auto;
  padding: 20px 24px 48px;
}
.main-tabs :deep(.el-tabs__header) {
  margin-bottom: 16px;
}
.block {
  margin-bottom: 16px;
}
.preline :deep(.el-alert__title),
.preline :deep(.el-alert__description) {
  white-space: pre-line;
}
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
.upload-text {
  color: var(--el-text-color-regular);
}
.run-bar {
  display: flex;
  align-items: center;
  gap: 14px;
  /* Bleed to the card edges: a sticky footer with the page background showed
     as a white strip against the dark card and hid the rounded corners. */
  margin: 20px -20px -20px;
  padding: 12px 20px;
  position: sticky;
  bottom: 0;
  z-index: 5;
  background: var(--el-card-bg-color, var(--el-bg-color-overlay));
  color: var(--el-text-color-primary);
  border-top: 1px solid var(--el-border-color-lighter);
  border-radius: 0 0 4px 4px;
}
@media (max-width: 720px) {
  .topbar {
    align-items: flex-start;
    flex-direction: column;
    gap: 10px;
    padding: 12px 16px;
  }
  .brand {
    align-items: flex-start;
  }
  .brand-copy {
    flex-direction: column;
    gap: 2px;
  }
  .content {
    padding: 14px 12px 32px;
  }
  .card-head {
    align-items: flex-start;
    flex-wrap: wrap;
  }
  .card-head .muted {
    width: 100%;
    margin-left: 30px;
  }
  .run-bar {
    align-items: stretch;
    flex-direction: column;
    gap: 8px;
  }
  .run-bar .el-button {
    width: 100%;
  }
}
</style>
