<template>
  <div v-if="report" class="result-panel">
    <div class="cards">
      <div class="card">
        <div class="label">帧数</div>
        <div class="value">{{ report.total_frames }}</div>
      </div>
      <div class="card">
        <div class="label">校验项</div>
        <div class="value">{{ checkTotal }}</div>
      </div>
      <div class="card pass">
        <div class="label">通过</div>
        <div class="value">{{ checkPass }}</div>
      </div>
      <div class="card" :class="{ fail: checkFail > 0 }">
        <div class="label">失败</div>
        <div class="value">{{ checkFail }}</div>
      </div>
      <div
        class="card"
        :class="rateClass(checkTotal ? checkPass / checkTotal : null)"
      >
        <div class="label">总通过率</div>
        <div class="value">{{ formatRate(checkPass, checkTotal) }}</div>
      </div>
      <div class="card" :class="rateClass(report.crc_rate, report.crc_total)">
        <div class="label">CRC</div>
        <div class="value">
          {{ formatRate(report.crc_pass, report.crc_total) }}
        </div>
        <div class="sub">{{ report.crc_pass }}/{{ report.crc_total }}</div>
      </div>
      <div class="card" :class="rateClass(report.rc_rate, report.rc_total)">
        <div class="label">RollingCounter</div>
        <div class="value">
          {{ formatRate(report.rc_pass, report.rc_total) }}
        </div>
        <div class="sub">{{ report.rc_pass }}/{{ report.rc_total }}</div>
      </div>
      <div class="card">
        <div class="label">耗时</div>
        <div class="value">{{ formatDuration(result.elapsed_ms) }}</div>
      </div>
    </div>

    <el-alert
      v-if="reportNote"
      type="warning"
      :closable="false"
      class="report-note"
      :title="reportNote"
    />

    <el-alert
      v-if="report.trace_truncated"
      type="warning"
      :closable="false"
      class="all-pass"
      :title="`只校验了前 ${report.trace_frame_limit} 帧（帧上限），其余帧未校验；以下通过率只代表这部分帧。`"
    />
    <el-alert
      v-if="report.check_total === 0"
      type="warning"
      :closable="false"
      class="all-pass"
      title="没有执行任何校验：DBC 里没有匹配到保护信号，或没有配置 CRC 算法。"
    />
    <el-alert
      v-else-if="report.crc_total === 0 && report.rc_total > 0"
      type="info"
      :closable="false"
      class="all-pass"
      title="仅校验 Rolling Counter：本次运行没有执行 CRC 校验。"
    />

    <section
      v-if="coverage && coverage.channels && coverage.channels.length"
      class="coverage-card"
    >
      <h3 class="subhead">通道覆盖率</h3>
      <div class="coverage-table-wrap">
        <table class="coverage-table">
          <thead>
            <tr>
              <th>通道</th>
              <th>DBC</th>
              <th>帧数</th>
              <th>已校验帧</th>
              <th>受保护 ID</th>
              <th>匹配 ID</th>
              <th>匹配率</th>
              <th>未校验 ID</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in coverage.channels" :key="row.channel">
              <td>
                <span class="channel-pill">CH{{ row.channel }}</span>
              </td>
              <td>{{ row.dbc || '-' }}</td>
              <td>{{ row.frames }}</td>
              <td>{{ row.verified_frames }}</td>
              <td>{{ row.protected_ids }}</td>
              <td>{{ row.matched_ids }}</td>
              <td>
                <span
                  class="ratio-pill"
                  :class="{
                    full: row.match_ratio === 1,
                    low:
                      row.match_ratio !== null &&
                      row.match_ratio !== undefined &&
                      row.match_ratio < 1,
                  }"
                >
                  {{ formatCoverageRatio(row) }}
                </span>
              </td>
              <td class="cell-unverified">
                {{ row.unverified_id_count
                }}<template v-if="row.unverified_ids.length">
                  : {{ row.unverified_ids.join(', ') }}</template
                >
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <div v-if="coverage.warnings.length" class="coverage-warnings">
        <div v-for="(warning, index) in coverage.warnings" :key="index">
          ⚠ {{ coverageWarning(warning) }}
        </div>
      </div>
    </section>

    <div class="toolbar">
      <el-button
        type="primary"
        :disabled="!result.report_url"
        @click="openReportPage"
      >
        <svg
          class="btn-icon"
          viewBox="0 0 24 24"
          width="15"
          height="15"
          fill="none"
          aria-hidden="true"
        >
          <path
            d="M12 4v11m0 0-4-4m4 4 4-4"
            stroke="currentColor"
            stroke-width="1.8"
            stroke-linecap="round"
            stroke-linejoin="round"
          />
          <path
            d="M5 19h14"
            stroke="currentColor"
            stroke-width="1.8"
            stroke-linecap="round"
          />
        </svg>
        下载 HTML 报告
      </el-button>
      <span class="muted">报告含逐帧十六进制视图与 CRC/RC 字节高亮。</span>
    </div>

    <div v-if="trends.length" class="trends">
      <div class="section-head trend-section-head">
        <h3 id="rc-trends-heading">Rolling Counter 趋势</h3>
        <span class="muted">
          {{ trends.length }} 个信号 · 异常 {{ failingTrends.length }} 个 /
          {{ trendEpisodeCount }} 段 ({{ trendErrorCount }} 帧)
          <template v-if="cleanTrendCount"
            >· 另有 {{ cleanTrendCount }} 个无异常</template
          >
          <template v-if="report.rc_trends_truncated"
            >（仅显示错误最多的前 {{ trends.length }} 个信号）</template
          >
          (横轴为实际时间戳, 阶梯线按帧保持到下一帧, 悬浮看每帧数值,
          拖动框选局部放大)
        </span>
        <el-switch
          v-if="cleanTrendCount"
          v-model="showCleanTrends"
          size="small"
          active-text="含无异常信号"
          aria-label="显示无异常信号"
        />
        <el-button
          size="small"
          :aria-pressed="chartsVisible"
          :disabled="!visibleTrends.length"
          @click="chartsVisible = !chartsVisible"
        >
          {{ chartsVisible ? '隐藏趋势图' : '查看趋势图' }}
        </el-button>
      </div>
      <div
        v-if="chartsVisible"
        class="trend-charts"
        aria-labelledby="rc-trends-heading"
      >
        <RcTrendChart v-for="t in visibleTrends" :key="t.key" :trend="t" />
        <p v-if="!visibleTrends.length" class="muted trend-empty">
          当前没有异常 Rolling Counter 信号；开启“含无异常信号”可查看全部趋势。
        </p>
      </div>
      <details v-if="visibleTrends.length" class="trend-alt">
        <summary>查看趋势数据文本（{{ visibleTrends.length }} 个信号）</summary>
        <ul>
          <li v-for="t in visibleTrends" :key="t.key">
            <strong>{{ t.signal }}</strong>（{{ t.frame_id_hex }}，{{
              t.frame_name
            }}）： {{ t.samples }} 个采样点，{{ t.errors }} 帧异常、{{
              t.episodes || 0
            }}
            段； 首值 {{ t.points[0]?.[1] ?? '无' }}，末值
            {{ t.points[t.points.length - 1]?.[1] ?? '无' }}。
          </li>
        </ul>
      </details>
    </div>

    <el-collapse class="setup">
      <el-collapse-item name="setup">
        <template #title>
          <span class="setup-title">运行信息</span>
          <el-tag size="small" type="info" class="tag-gap">{{
            frameLimitLabel
          }}</el-tag>
          <el-tag size="small" type="info" class="tag-gap"
            >{{ setup.dbc_names.length }} 个 DBC</el-tag
          >
          <el-tag
            v-if="setup.dataid_entries"
            size="small"
            type="info"
            class="tag-gap"
          >
            DataID {{ setup.dataid_entries }} 条
          </el-tag>
        </template>
        <ul class="notes">
          <li v-for="(note, i) in setup.notes" :key="i" class="mono">
            {{ note }}
          </li>
          <li
            v-for="(warning, i) in setup.config_warnings || []"
            :key="'w' + i"
            class="mono warn-text"
          >
            {{ warning }}
          </li>
        </ul>
        <p v-if="channelList.length" class="muted">
          通道映射:
          <span
            v-for="ch in channelList"
            :key="ch.channel"
            class="mono channel-gap"
          >
            CH{{ ch.channel }} → {{ ch.dbc }}
          </span>
        </p>
      </el-collapse-item>
    </el-collapse>

    <el-alert
      v-if="report.check_total > 0 && report.check_fail === 0"
      type="success"
      :closable="false"
      class="all-pass"
      :title="`全部通过：${report.check_total} 项校验（CRC ${report.crc_total} / RC ${report.rc_total}）`"
    />

    <template v-else-if="report.check_fail > 0">
      <el-alert
        v-if="!failureTotal"
        type="warning"
        :closable="false"
        class="all-pass"
        title="结果体积超过上限，失败明细已省略；帧数/通过率等汇总仍然有效，完整逐帧内容请下载 HTML 报告。"
      />
      <div class="section-head">
        <h3>失败明细</h3>
        <el-input
          v-model="failureSearch"
          size="small"
          clearable
          aria-label="按报文 / 信号 / 说明过滤失败项"
          placeholder="按报文 / 信号 / 说明过滤"
          class="search"
        />
        <span class="muted">
          {{ filteredFailures.length }} 组 / {{ failureTotal }} 条
          <template v-if="report.failures_truncated && failureTotal"
            >(仅列出前 {{ failureTotal }} 条)</template
          >
        </span>
      </div>
      <el-table
        :data="filteredFailures"
        size="small"
        class="table"
        max-height="520"
      >
        <el-table-column label="报文" width="170">
          <template #default="{ row }">
            <div class="frame-cell">
              <div class="frame-line">
                <span class="mono frame-id">{{ row.frame_id_hex }}</span>
                <el-tag
                  v-if="row.channel"
                  size="small"
                  type="info"
                  effect="plain"
                >
                  CH{{ row.channel }}
                </el-tag>
              </div>
              <div class="frame-name" :title="row.frame_name">
                {{ row.frame_name }}
              </div>
            </div>
          </template>
        </el-table-column>
        <el-table-column
          prop="signal"
          label="信号"
          width="150"
          show-overflow-tooltip
        />
        <el-table-column label="算法" width="210" show-overflow-tooltip>
          <template #default="{ row }">
            <el-tag
              size="small"
              effect="plain"
              class="algo-tag"
              :type="row.algorithm === 'crc' ? 'primary' : 'success'"
            >
              {{
                row.crc_algorithm ||
                (row.algorithm === 'crc' ? 'CRC' : 'RollingCounter')
              }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="期望" width="146" show-overflow-tooltip>
          <template #default="{ row }"
            ><span class="mono hex-cell">{{ row.expected_hex }}</span></template
          >
        </el-table-column>
        <el-table-column label="实际" width="146" show-overflow-tooltip>
          <template #default="{ row }"
            ><span class="mono hex-cell fail-text">{{
              row.actual_hex
            }}</span></template
          >
        </el-table-column>
        <el-table-column label="首次失败 (s)" width="92">
          <template #default="{ row }">
            <span class="mono">{{ formatTimestamp(row.timestamp) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="末次失败 (s)" width="92">
          <template #default="{ row }">
            <span class="mono">{{ formatTimestamp(row.last_timestamp) }}</span>
          </template>
        </el-table-column>
        <el-table-column
          prop="detail"
          label="说明"
          min-width="150"
          show-overflow-tooltip
        />
        <el-table-column label="次数/帧" width="70" align="right">
          <template #default="{ row }">
            <span :class="{ 'fail-text': row.count > 1 }">{{ row.count }}</span>
          </template>
        </el-table-column>
      </el-table>
      <p v-if="failureTotal" class="muted mono">
        首次失败时间 {{ formatTimestamp(report.failures[0].timestamp) }} s
      </p>
    </template>

    <div class="section-head">
      <h3>报文汇总</h3>
      <el-switch
        v-model="onlyFailingFrames"
        size="small"
        active-text="只看有失败的报文"
      />
      <span class="muted">{{ frameList.length }} 个报文</span>
    </div>
    <el-table :data="frameList" size="small" class="table" max-height="520">
      <el-table-column type="expand">
        <template #default="{ row }">
          <div class="signals">
            <div
              v-for="sig in row.signals"
              :key="sig.signal"
              class="signal-row"
            >
              <span class="mono sig-name">{{ sig.signal }}</span>
              <el-tag
                size="small"
                :type="sig.algorithm === 'crc' ? 'primary' : 'success'"
              >
                {{ sig.crc_algorithm || sig.algorithm }}
              </el-tag>
              <span class="mono" :class="sig.fail ? 'fail-text' : 'pass-text'">
                {{ sig.pass }}/{{ sig.total }} 通过
              </span>
              <span v-if="sig.last_detail" class="muted small">{{
                sig.last_detail
              }}</span>
            </div>
          </div>
        </template>
      </el-table-column>
      <el-table-column label="报文" width="200">
        <template #default="{ row }">
          <div class="frame-cell">
            <span class="mono frame-id">{{ row.frame_id_hex }}</span>
            <span class="frame-name" :title="row.frame_name">{{
              row.frame_name
            }}</span>
          </div>
        </template>
      </el-table-column>
      <el-table-column label="通道" width="80">
        <template #default="{ row }">CH{{ row.channel }}</template>
      </el-table-column>
      <el-table-column
        prop="dbc_source"
        label="DBC"
        min-width="180"
        show-overflow-tooltip
      />
      <el-table-column label="通过 / 总数" width="130">
        <template #default="{ row }">
          <span class="mono">{{ row.pass }}/{{ row.total }}</span>
        </template>
      </el-table-column>
      <el-table-column label="失败" width="90">
        <template #default="{ row }">
          <span class="mono" :class="{ 'fail-text': row.fail > 0 }">{{
            row.fail
          }}</span>
        </template>
      </el-table-column>
      <el-table-column label="通过率" width="110">
        <template #default="{ row }">{{ formatPercent(row.rate) }}</template>
      </el-table-column>
    </el-table>
    <p v-if="report.frames_truncated && frameTotal" class="muted">
      报文较多,仅列出失败最多的前 {{ frameTotal }} 个;完整内容见 HTML 报告。
    </p>
  </div>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { downloadReport } from '../api.js'
import {
  formatDuration,
  formatPercent,
  formatRate,
  formatTimestamp,
} from '../format.js'
import { failureRows, frameRows } from '../projects.js'
import RcTrendChart from './RcTrendChart.vue'

const props = defineProps({
  result: { type: Object, required: true },
})

const failureSearch = ref('')
const onlyFailingFrames = ref(false)
const chartsVisible = ref(false)
const showCleanTrends = ref(false)

const report = computed(() => props.result?.reports?.[0] || null)
// 后端会按结果体积上限裁剪明细(failures/frames 可能被整个省略),
// 模板里不能用 report.failures.length 直接访问,否则整块结果面板渲染失败。
const failureTotal = computed(() => report.value?.failures?.length ?? 0)
const frameTotal = computed(() => report.value?.frames?.length ?? 0)
// 后端按通道统计覆盖率:哪些 ID 受保护、实际匹配多少、哪些帧未校验
const coverage = computed(() => report.value?.coverage || null)

function formatCoverageRatio(row) {
  if (row.match_ratio === null || row.match_ratio === undefined) return '-'
  return `${Math.round(row.match_ratio * 100)}%`
}

function coverageWarning(warning) {
  if (warning.code === 'low_match') {
    return `CH${warning.channel} 仅匹配 ${warning.matched}/${warning.protected} 个受保护 CAN ID`
  }
  if (warning.code === 'no_protection') {
    return `CH${warning.channel} 有 ${warning.frames} 帧但没有受保护信号`
  }
  if (warning.code === 'no_frames') {
    return `CH${warning.channel} 的 DBC 定义了 ${warning.protected} 个受保护 ID,但 trace 中没有该通道的帧`
  }
  return ''
}
// HTML 报告的提示(如帧上限导致的未校验范围)
const reportNote = computed(() => props.result?.report_note || '')
const setup = computed(() => props.result?.setup || { dbc_names: [] })

// RC 趋势数据(后端已抽稀);同一帧在多个通道时各自一条
// 校验项/通过/失败按「每次校验」计:RC 连续失败折叠成一条 verdict,数
// verdict 会把 1800 个失败帧缩成 1(卡片和趋势图对不上)。
const checkTotal = computed(
  () => report.value?.check_total ?? report.value?.total_verdicts ?? 0,
)
const checkPass = computed(
  () => report.value?.check_pass ?? report.value?.pass_count ?? 0,
)
const checkFail = computed(
  () => report.value?.check_fail ?? report.value?.fail_count ?? 0,
)

const trends = computed(() =>
  (report.value?.rc_trends || []).map((t) => ({
    ...t,
    key: `${t.frame_id}-${t.channel}-${t.signal}`,
  })),
)
// 正确的 RC 信号默认不展示:趋势区只列异常信号,需要时用开关展开无异常信号。
const failingTrends = computed(() => trends.value.filter((t) => t.errors > 0))
const cleanTrendCount = computed(
  () => trends.value.length - failingTrends.value.length,
)
const visibleTrends = computed(() =>
  showCleanTrends.value ? trends.value : failingTrends.value,
)
watch(
  () => props.result,
  () => {
    showCleanTrends.value = false
  },
)
const trendErrorCount = computed(() =>
  trends.value.reduce((sum, t) => sum + t.errors, 0),
)
// 连续异常段数:一个卡死计数器连续失败上千帧时,只看帧数会读成上千次独立错误。
const trendEpisodeCount = computed(() =>
  trends.value.reduce((sum, t) => sum + (t.episodes || 0), 0),
)

const frameLimitLabel = computed(() =>
  setup.value.max_frames ? `${setup.value.max_frames} 帧上限` : '不限帧数',
)

const channelList = computed(() =>
  Object.entries(setup.value.channels || {}).map(([channel, dbc]) => ({
    channel,
    dbc,
  })),
)

const failures = computed(() => (report.value ? failureRows(report.value) : []))
const filteredFailures = computed(() => {
  const query = failureSearch.value.trim().toLowerCase()
  if (!query) return failures.value
  return failures.value.filter((row) =>
    [
      row.frame_id_hex,
      row.frame_name,
      row.signal,
      row.detail,
      row.dbc_source,
    ].some((field) =>
      String(field || '')
        .toLowerCase()
        .includes(query),
    ),
  )
})

const frameList = computed(() =>
  report.value ? frameRows(report.value, onlyFailingFrames.value) : [],
)

function rateClass(rate, total = 1) {
  if (rate === null || rate === undefined || !total) return ''
  return rate >= 1 ? 'pass' : 'fail'
}

async function openReportPage() {
  if (!props.result.report_url) return
  try {
    await downloadReport(props.result.report_url)
  } catch (err) {
    ElMessage.error(err.message)
  }
}
</script>

<style scoped>
.result-panel {
  display: flex;
  flex-direction: column;
}

.coverage-card {
  margin-bottom: 18px;
  border: 1px solid var(--cv-border);
  border-radius: var(--cv-radius);
  background: var(--cv-surface);
  padding: 12px 14px 12px;
}

.subhead {
  margin: 0 0 6px;
  font-size: 13px;
  font-weight: 650;
  color: var(--cv-text);
}

.coverage-table-wrap {
  overflow-x: auto;
}

.coverage-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
  font-variant-numeric: tabular-nums;
}

.coverage-table th,
.coverage-table td {
  text-align: left;
  padding: 9px 10px;
  border-bottom: 1px solid var(--cv-border);
  white-space: nowrap;
  vertical-align: middle;
  color: var(--cv-text-soft);
}

.coverage-table th {
  color: var(--cv-muted);
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.03em;
}

.coverage-table tbody tr:last-child td {
  border-bottom: 0;
}

.coverage-table tbody tr:hover td {
  background: var(--cv-surface-2);
}

.channel-pill {
  display: inline-flex;
  align-items: center;
  padding: 2px 8px;
  border-radius: 4px;
  font-family: var(--font-mono);
  font-size: 11px;
  font-weight: 600;
  color: var(--cv-data);
  background: var(--cv-data-soft);
  border: 1px solid var(--cv-data-border);
}

.ratio-pill {
  display: inline-flex;
  align-items: center;
  padding: 2px 8px;
  border-radius: 4px;
  font-family: var(--font-mono);
  font-size: 11px;
  font-weight: 600;
  color: var(--cv-text-soft);
  background: var(--cv-surface-3);
}

.ratio-pill.full {
  color: var(--cv-success);
  background: var(--cv-success-soft);
}

.ratio-pill.low {
  color: var(--cv-warning);
  background: var(--cv-warning-soft);
}

.coverage-table td.cell-unverified {
  white-space: normal;
  overflow-wrap: anywhere;
  min-width: 120px;
  max-width: 480px;
  color: var(--cv-text-soft);
  font-size: 12px;
  line-height: 1.65;
  font-family: var(--font-mono);
}

.coverage-warnings {
  margin-top: 8px;
  padding-top: 10px;
  border-top: 1px solid var(--cv-border);
  color: var(--cv-warning);
  font-size: 12px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

/* Summary readout strip: flat cells, value-forward, no decorative chrome. */
.cards {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(118px, 1fr));
  gap: 8px;
  margin-bottom: 18px;
}

.card {
  min-width: 0;
  padding: 11px 13px 12px;
  border-radius: var(--cv-radius);
  border: 1px solid var(--cv-border);
  background: var(--cv-surface);
}

.card .label {
  font-size: 11px;
  font-weight: 600;
  color: var(--cv-muted);
  letter-spacing: 0.04em;
}

.card .value {
  font-family: var(--font-mono);
  font-size: 21px;
  font-weight: 600;
  line-height: 1.25;
  margin-top: 4px;
  font-variant-numeric: tabular-nums;
  color: var(--cv-text);
}

.card .sub {
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--cv-muted);
  margin-top: 2px;
  font-variant-numeric: tabular-nums;
}

.card.pass {
  border-color: var(--cv-success-border);
  background: var(--cv-success-soft);
}

.card.pass .value {
  color: var(--cv-success);
}

.card.fail {
  border-color: var(--cv-danger-border);
  background: var(--cv-danger-soft);
}

.card.fail .value {
  color: var(--cv-danger);
}

.toolbar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
  margin: 2px 0 16px;
}

.btn-icon {
  margin-right: 6px;
  vertical-align: -2px;
}

.setup {
  margin-bottom: 18px;
  border: 1px solid var(--cv-border);
  border-radius: var(--cv-radius);
  overflow: hidden;
  background: var(--cv-surface);
}

.setup :deep(.el-collapse-item__header) {
  height: 44px;
  padding: 0 14px;
  border-bottom: 0;
  background: transparent;
  color: var(--cv-text-soft);
  font-size: 13px;
}

.setup :deep(.el-collapse-item__wrap) {
  border-bottom: 0;
  background: transparent;
}

.setup :deep(.el-collapse-item__content) {
  padding: 0 14px 14px;
}

.setup-title {
  font-weight: 600;
  color: var(--cv-text);
}

.notes {
  margin: 0;
  padding-left: 18px;
  font-size: 12px;
  line-height: 1.8;
  color: var(--cv-text-soft);
  overflow-wrap: anywhere;
}

.frame-cell {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
  line-height: 1.4;
}

.frame-line {
  display: flex;
  align-items: center;
  gap: 6px;
}

.frame-id {
  font-weight: 600;
  color: var(--cv-text);
}

.frame-name {
  color: var(--cv-text-soft);
  font-size: 12px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.hex-cell {
  white-space: nowrap;
}

.algo-tag {
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  font-family: var(--font-mono);
  font-size: 11px;
}

.algo-tag :deep(.el-tag__content) {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.tag-gap {
  margin-left: 6px;
}

.channel-gap {
  margin-right: 12px;
}

.small {
  font-size: 11px;
}

.section-head {
  display: flex;
  align-items: center;
  gap: 12px;
  margin: 22px 0 10px;
  flex-wrap: wrap;
}

.section-head h3 {
  margin: 0;
  font-size: 15px;
  font-weight: 650;
  letter-spacing: 0.01em;
  color: var(--cv-text);
}

.search {
  width: 240px;
  margin-left: auto;
}

.report-note {
  margin-bottom: 12px;
}

.table {
  width: 100%;
  --el-table-bg-color: var(--cv-surface);
  --el-table-tr-bg-color: var(--cv-surface);
  --el-table-header-bg-color: var(--cv-surface-2);
  --el-table-row-hover-bg-color: var(--cv-row-hover);
  --el-table-border-color: var(--cv-border);
  --el-table-header-text-color: var(--cv-muted);
  --el-table-text-color: var(--cv-text-soft);
  border: 1px solid var(--cv-border);
  border-radius: var(--cv-radius);
  overflow: hidden;
}

.table :deep(th.el-table__cell) {
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.03em;
  color: var(--cv-muted);
}

.table :deep(.cell) {
  line-height: 1.55;
}

.table :deep(.el-table__inner-wrapper::before) {
  display: none;
}

.fail-text {
  color: var(--cv-danger);
  font-weight: 600;
}

.warn-text {
  color: var(--cv-warning);
}

.pass-text {
  color: var(--cv-success);
}

.all-pass {
  margin-bottom: 8px;
}

.trends {
  margin-bottom: 18px;
}

.trend-section-head {
  align-items: flex-start;
  flex-wrap: wrap;
  margin-top: 0;
}

.trend-section-head .muted {
  flex: 1 1 280px;
  line-height: 1.6;
}

.trend-section-head .el-button {
  margin-left: auto;
}

.trend-empty {
  margin: 4px 0 10px;
}

.trend-alt {
  margin: 8px 0 16px;
  padding: 10px 12px;
  border: 1px solid var(--cv-border);
  border-radius: var(--cv-radius);
  background: var(--cv-surface);
  color: var(--cv-muted);
  font-size: 12px;
}

.trend-alt summary {
  cursor: pointer;
  width: fit-content;
  color: var(--cv-text-soft);
}

.trend-alt ul {
  padding-left: 20px;
  line-height: 1.8;
  margin: 8px 0 0;
}

.trend-alt li {
  overflow-wrap: anywhere;
}

.trend-alt strong {
  color: var(--cv-text);
}

.signals {
  padding: 8px 14px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.signal-row {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 12px;
  flex-wrap: wrap;
}

.sig-name {
  min-width: 180px;
  font-weight: 500;
  color: var(--cv-text);
}

@media (max-width: 640px) {
  .cards {
    grid-template-columns: repeat(auto-fit, minmax(104px, 1fr));
  }

  .toolbar,
  .section-head {
    align-items: flex-start;
    flex-wrap: wrap;
  }

  .toolbar .muted,
  .section-head > .muted {
    width: 100%;
  }

  .search {
    width: 100%;
    margin-left: 0;
  }

  .trend-section-head .el-button {
    margin-left: 0;
  }

  .signal-row {
    align-items: flex-start;
  }

  .sig-name {
    min-width: 0;
    overflow-wrap: anywhere;
  }
}
</style>
