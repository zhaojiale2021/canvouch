<template>
  <div class="page">
    <header class="topbar">
      <div class="topbar-inner">
        <div class="brand">
          <img
            class="brand-logo"
            :src="logoUrl"
            alt=""
            width="34"
            height="34"
          />
          <div class="brand-copy">
            <h1>CanVouch</h1>
            <span class="subtitle"
              >DBC 感知的 CRC / Rolling Counter / E2E 保护校验</span
            >
          </div>
        </div>
        <div class="topbar-actions">
          <ThemeToggle />
          <VersionPanel />
        </div>
      </div>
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
            @refresh="refreshProjects"
          />

          <!-- 2. trace -->
          <el-card class="block" shadow="never">
            <template #header>
              <div class="card-head">
                <svg
                  class="section-icon"
                  viewBox="0 0 24 24"
                  fill="none"
                  aria-hidden="true"
                >
                  <path
                    d="M12 15V4m0 0L7.5 8.5M12 4l4.5 4.5M4 15v2.5A2.5 2.5 0 0 0 6.5 20h11a2.5 2.5 0 0 0 2.5-2.5V15"
                    stroke="currentColor"
                    stroke-width="1.8"
                    stroke-linecap="round"
                    stroke-linejoin="round"
                  />
                </svg>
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
              <div class="upload-box">
                <span class="upload-icon" aria-hidden="true">
                  <svg viewBox="0 0 24 24" width="22" height="22" fill="none">
                    <path
                      d="M12 16V4m0 0L7.5 8.5M12 4l4.5 4.5"
                      stroke="currentColor"
                      stroke-width="1.8"
                      stroke-linecap="round"
                      stroke-linejoin="round"
                    />
                    <path
                      d="M4 15v2.5A2.5 2.5 0 0 0 6.5 20h11a2.5 2.5 0 0 0 2.5-2.5V15"
                      stroke="currentColor"
                      stroke-width="1.8"
                      stroke-linecap="round"
                    />
                  </svg>
                </span>
                <div class="upload-text">
                  把 trace 文件拖到这里，或<em>点击选择</em>
                </div>
              </div>
              <template #tip>
                <div class="muted upload-tip">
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
                <svg
                  class="section-icon"
                  viewBox="0 0 24 24"
                  fill="none"
                  aria-hidden="true"
                >
                  <path
                    d="M4 7h10m4 0h2M4 17h4m4 0h8M4 12h16"
                    stroke="currentColor"
                    stroke-width="1.8"
                    stroke-linecap="round"
                  />
                  <circle
                    cx="16"
                    cy="7"
                    r="2"
                    stroke="currentColor"
                    stroke-width="1.8"
                  />
                  <circle
                    cx="10"
                    cy="17"
                    r="2"
                    stroke="currentColor"
                    stroke-width="1.8"
                  />
                </svg>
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
              <div class="option">
                <span class="option-label">报告语言</span>
                <el-radio-group
                  v-model="reportLanguage"
                  size="small"
                  :disabled="running"
                >
                  <el-radio-button value="">配置默认</el-radio-button>
                  <el-radio-button value="zh">中文</el-radio-button>
                  <el-radio-button value="en">English</el-radio-button>
                </el-radio-group>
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
            :class="['job-status', 'block', jobStatus]"
            role="status"
            aria-live="polite"
            aria-atomic="true"
          >
            <span class="status-dot" aria-hidden="true"></span>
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

          <section
            v-if="result"
            id="result-panel"
            ref="resultPanel"
            class="block result-section"
            tabindex="-1"
            aria-live="polite"
          >
            <div class="result-head">
              <svg
                class="section-icon"
                viewBox="0 0 24 24"
                fill="none"
                aria-hidden="true"
              >
                <path
                  d="M6 4h9l3 3v13H6z"
                  stroke="currentColor"
                  stroke-width="1.8"
                  stroke-linejoin="round"
                />
                <path
                  d="M9 12h6M9 16h4"
                  stroke="currentColor"
                  stroke-width="1.8"
                  stroke-linecap="round"
                />
              </svg>
              <h2>校验结果</h2>
              <span class="muted mono">
                {{ result.trace_name }} · {{ result.project_id }}
              </span>
            </div>
            <ResultPanel :result="result" />
          </section>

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
import {
  computed,
  nextTick,
  onBeforeUnmount,
  onMounted,
  reactive,
  ref,
} from 'vue'
import { ElMessage } from 'element-plus'
import logoUrl from './assets/canvouch-logo.svg'
import ThemeToggle from './components/ThemeToggle.vue'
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
const reportLanguage = ref('')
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
    const element = resultPanel.value?.$el || resultPanel.value
    element?.focus?.()
    element?.scrollIntoView?.({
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
      reportLanguage: reportLanguage.value,
      onProgress,
      signal,
    }),
  )
}

async function refreshProjects() {
  await loadProjects()
  if (!loadError.value) {
    ElMessage.success(`已刷新项目列表（${projects.value.length} 个项目）`)
  }
}

// 复制新项目目录后切回浏览器即可看到:服务端每次请求都会按目录 stat
// 签名重新扫描,前端只需重新拉取列表。
function onWindowFocus() {
  if (typeof document !== 'undefined' && document.hidden) return
  if (running.value || projectLoading.value) return
  loadProjects()
}

function runSample(traceName) {
  return executeVerification(({ onProgress, signal }) =>
    verifySample({
      projectId: projectId.value,
      traceName,
      maxFrames: maxFramesPayload(),
      onlyFailures: onlyFailures.value,
      reportLanguage: reportLanguage.value,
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
  window.addEventListener('focus', onWindowFocus)
})

onBeforeUnmount(() => {
  window.removeEventListener('focus', onWindowFocus)
})
</script>

<style scoped>
.page {
  min-height: 100vh;
}

.topbar {
  position: sticky;
  top: 0;
  z-index: 20;
  background: var(--cv-ink);
  border-bottom: 1px solid var(--cv-ink-border);
}

.topbar-inner {
  max-width: 1320px;
  margin: 0 auto;
  padding: 12px 24px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
}

.brand {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
}

.brand-logo {
  display: block;
  width: 34px;
  height: 34px;
  flex: 0 0 auto;
  border-radius: 8px;
}

.brand-copy {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 4px 12px;
  min-width: 0;
}

.brand h1 {
  margin: 0;
  font-family: var(--font-display);
  font-size: 20px;
  font-weight: 600;
  letter-spacing: 0.02em;
  line-height: 1.2;
  color: var(--cv-ink-text);
}

.topbar-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.subtitle {
  color: var(--cv-ink-soft);
  font-size: 12px;
}

.content {
  width: 100%;
  max-width: 1320px;
  margin: 0 auto;
  padding: 22px 24px 56px;
}

.main-tabs :deep(.el-tabs__header) {
  margin-bottom: 18px;
}

.main-tabs :deep(.el-tabs__nav-wrap::after) {
  height: 1px;
  background: var(--cv-border);
}

.main-tabs :deep(.el-tabs__item) {
  height: 44px;
  padding: 0 18px;
  font-size: 15px;
  font-weight: 600;
  color: var(--cv-muted);
}

.main-tabs :deep(.el-tabs__item.is-active) {
  color: var(--cv-text);
}

.main-tabs :deep(.el-tabs__active-bar) {
  height: 3px;
  border-radius: 3px 3px 0 0;
  background: var(--cv-accent);
}

.block {
  margin-bottom: 18px;
}

.preline :deep(.el-alert__title),
.preline :deep(.el-alert__description) {
  white-space: pre-line;
}

:deep(.el-upload-dragger) {
  padding: 26px 16px;
  border: 1px dashed var(--cv-border-strong);
  border-radius: 0;
  background: var(--cv-surface-2);
  transition:
    border-color 0.16s ease,
    background 0.16s ease;
}

:deep(.el-upload-dragger:hover) {
  border-color: var(--cv-accent);
  background: var(--cv-accent-soft);
}

.upload-box {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
}

.upload-icon {
  display: grid;
  place-items: center;
  width: 40px;
  height: 40px;
  border-radius: var(--cv-radius);
  color: var(--cv-accent);
  background: var(--cv-accent-soft);
  border: 1px solid var(--cv-accent-border);
}

.upload-text {
  color: var(--cv-text-soft);
  font-size: 14px;
}

.upload-text em {
  font-style: normal;
  font-weight: 600;
  color: var(--cv-accent-strong);
}

.upload-tip {
  margin-top: 8px;
}

.options {
  gap: 0;
}

.option {
  padding: 12px 2px;
  min-height: 52px;
}

.option + .option {
  border-top: 1px solid var(--cv-border);
}

.option-label {
  flex-basis: 92px;
  width: 92px;
  font-weight: 500;
}

.run-bar {
  display: flex;
  align-items: center;
  gap: 14px;
  /* Bleed to the card edges so the sticky footer sits flush with the paper
     card and hides nothing behind a rounded corner. */
  margin: 20px -20px -20px;
  padding: 14px 20px;
  position: sticky;
  bottom: 0;
  z-index: 5;
  background: var(--cv-surface);
  color: var(--cv-text);
  border-top: 1px solid var(--cv-border);
  border-radius: 0 0 var(--cv-radius) var(--cv-radius);
}

.run-bar .el-button--primary {
  min-width: 132px;
}

/* The result is a flat section on the page: cards inside it stand on their
   own instead of nesting inside another bordered container. The negative
   side margin cancels the padding so the inner cards align with the page
   grid while the focus outline keeps an inset. */
.result-section {
  margin: 0 -8px 18px;
  padding: 6px 8px 8px;
  outline: none;
}

.result-section:focus-visible {
  outline: 2px solid var(--cv-accent);
  outline-offset: 4px;
  border-radius: var(--cv-radius-sm);
}

.result-head {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  padding-bottom: 10px;
  margin-bottom: 14px;
  border-bottom: 1px solid var(--cv-border-strong);
}

.result-head h2 {
  margin: 0;
  font-family: var(--font-display);
  font-size: 17px;
  font-weight: 600;
  letter-spacing: 0.01em;
  color: var(--cv-text);
}

.result-head .muted {
  margin-left: auto;
}

.job-status {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 16px;
  border: 1px solid var(--cv-border);
  border-radius: var(--cv-radius);
  background: var(--cv-surface);
  font-size: 13px;
  color: var(--cv-text-soft);
}

.job-status .status-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--cv-accent);
  box-shadow: 0 0 0 4px var(--cv-accent-soft);
}

.job-status.running .status-dot,
.job-status.queued .status-dot {
  animation: status-pulse 1.4s ease-in-out infinite;
}

.job-status.succeeded .status-dot {
  background: var(--cv-success);
  box-shadow: 0 0 0 4px var(--cv-success-soft);
}

.job-status.failed .status-dot,
.job-status.error .status-dot {
  background: var(--cv-danger);
  box-shadow: 0 0 0 4px var(--cv-danger-soft);
}

.job-status.cancelled .status-dot {
  background: var(--cv-muted);
  box-shadow: none;
}

.job-status .mono {
  margin-left: auto;
  color: var(--cv-muted);
}

@keyframes status-pulse {
  50% {
    opacity: 0.35;
  }
}

@media (max-width: 720px) {
  .topbar-inner {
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
  }

  .card-head .muted {
    width: 100%;
    margin-left: 0;
  }

  .option-label {
    flex-basis: 100%;
    width: 100%;
    line-height: 1.4;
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
