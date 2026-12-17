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

    <el-card
      v-if="coverage && coverage.channels && coverage.channels.length"
      class="coverage-card"
      shadow="never"
    >
      <template #header>
        <span>通道覆盖率</span>
      </template>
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
              <td>CH{{ row.channel }}</td>
              <td>{{ row.dbc || '-' }}</td>
              <td>{{ row.frames }}</td>
              <td>{{ row.verified_frames }}</td>
              <td>{{ row.protected_ids }}</td>
              <td>{{ row.matched_ids }}</td>
              <td>{{ formatCoverageRatio(row) }}</td>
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
    </el-card>

    <div class="toolbar">
      <template v-if="result.report_parts > 1">
        <el-select
          v-model="reportPage"
          class="report-page-select"
          aria-label="选择报告页"
        >
          <el-option
            v-for="pageNo in result.report_parts"
            :key="pageNo"
            :label="`第 ${pageNo} / ${result.report_parts} 页`"
            :value="pageNo"
          />
        </el-select>
        <el-button type="primary" @click="openReportPage">
          下载本页 HTML
        </el-button>
        <el-button v-if="result.report_zip_url" @click="openReportZip">
          打包下载全部（{{ result.report_parts }} 页）
        </el-button>
        <span class="muted">
          每页一个独立
          HTML；逐页下载到同一文件夹后，可用顶部导航翻页和跨页搜索。
        </span>
      </template>
      <template v-else>
        <el-button
          type="primary"
          :disabled="!result.report_url"
          @click="openReportPage"
        >
          下载 HTML 报告
        </el-button>
        <span class="muted">报告含逐帧十六进制视图与 CRC/RC 字节高亮。</span>
      </template>
    </div>

    <!-- 有效采样点走共享 defs marker(与 HTML 报告同一颗),整页只定义一次 -->
    <svg width="0" height="0" style="position: absolute" aria-hidden="true">
      <defs>
        <marker
          id="rc-pt"
          viewBox="0 0 8 8"
          refX="4"
          refY="4"
          markerWidth="8"
          markerHeight="8"
          markerUnits="userSpaceOnUse"
        >
          <circle
            cx="4"
            cy="4"
            r="2.8"
            fill="#3987e5"
            stroke="#14171f"
            stroke-width="1.2"
          />
        </marker>
      </defs>
    </svg>

    <div v-if="trends.length" class="trends">
      <div class="section-head trend-section-head">
        <h3 id="rc-trends-heading">Rolling Counter 趋势</h3>
        <span class="muted">
          {{ trends.length }} 个信号 · 异常 {{ trendEpisodeCount }} 段 ({{
            trendErrorCount
          }}
          帧)
          <template v-if="report.rc_trends_truncated"
            >（仅显示错误最多的前 {{ trends.length }} 个信号）</template
          >
          (横轴为相对 t0 的精确时间,悬浮看每帧数值)
        </span>
        <el-button
          size="small"
          :aria-pressed="chartsVisible"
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
        <RcTrendChart v-for="t in trends" :key="t.key" :trend="t" />
      </div>
      <details class="trend-alt">
        <summary>查看趋势数据文本（{{ trends.length }} 个信号）</summary>
        <ul>
          <li v-for="t in trends" :key="t.key">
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
        <el-table-column label="报文" width="190">
          <template #default="{ row }">
            <span class="mono">{{ row.frame_id_hex }}</span>
            <span class="frame-name">{{ row.frame_name }}</span>
            <el-tag v-if="row.channel" size="small" type="info" class="tag-gap"
              >CH{{ row.channel }}</el-tag
            >
          </template>
        </el-table-column>
        <el-table-column prop="signal" label="信号" min-width="150" />
        <el-table-column label="算法" width="170">
          <template #default="{ row }">
            <el-tag
              size="small"
              :type="row.algorithm === 'crc' ? 'primary' : 'success'"
            >
              {{
                row.crc_algorithm ||
                (row.algorithm === 'crc' ? 'CRC' : 'RollingCounter')
              }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="期望" width="90">
          <template #default="{ row }"
            ><span class="mono">{{ row.expected_hex }}</span></template
          >
        </el-table-column>
        <el-table-column label="实际" width="90">
          <template #default="{ row }"
            ><span class="mono fail-text">{{ row.actual_hex }}</span></template
          >
        </el-table-column>
        <el-table-column label="首次失败 (s)" width="120">
          <template #default="{ row }">
            <span class="mono">{{ formatTimestamp(row.timestamp) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="末次失败 (s)" width="120">
          <template #default="{ row }">
            <span class="mono">{{ formatTimestamp(row.last_timestamp) }}</span>
          </template>
        </el-table-column>
        <el-table-column
          prop="detail"
          label="说明"
          min-width="260"
          show-overflow-tooltip
        />
        <el-table-column label="次数/帧" width="80">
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
          <span class="mono">{{ row.frame_id_hex }}</span>
          <span class="frame-name">{{ row.frame_name }}</span>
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
import { computed, ref } from 'vue'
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
const reportPage = ref(1)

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

async function downloadUrl(url) {
  if (!url) return
  try {
    await downloadReport(url)
  } catch (err) {
    ElMessage.error(err.message)
  }
}

function openReportPage() {
  const urls = props.result.report_page_urls
  const url =
    (Array.isArray(urls) && urls[reportPage.value - 1]) ||
    props.result.report_url
  downloadUrl(url)
}

function openReportZip() {
  downloadUrl(props.result.report_zip_url)
}
</script>

<style scoped>
.coverage-card {
  margin-bottom: 16px;
}
.coverage-table-wrap {
  overflow-x: auto;
}
.coverage-table {
  width: 100%;
  min-width: 900px;
  border-collapse: collapse;
  font-size: 13px;
  font-family:
    -apple-system, BlinkMacSystemFont, 'Segoe UI', 'PingFang SC',
    'Microsoft YaHei', 'Noto Sans SC', sans-serif;
  font-variant-numeric: tabular-nums;
}
.coverage-table th,
.coverage-table td {
  text-align: left;
  padding: 8px 10px;
  border-bottom: 1px solid var(--el-border-color-lighter);
  white-space: nowrap;
  vertical-align: top;
}
.coverage-table th {
  color: var(--el-text-color-secondary);
  font-size: 12px;
  font-weight: 600;
}
.coverage-table td.cell-unverified {
  white-space: normal;
  overflow-wrap: anywhere;
  min-width: 360px;
  color: var(--el-text-color-regular);
  font-size: 12px;
  line-height: 1.65;
  font-family:
    ui-monospace, SFMono-Regular, Consolas, 'Courier New', 'Microsoft YaHei',
    monospace;
}
.coverage-warnings {
  margin-top: 10px;
  color: var(--el-color-warning);
  font-size: 12px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.cards {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  margin-bottom: 16px;
}
.card {
  background: var(--el-fill-color-darker);
  border-radius: 8px;
  padding: 10px 18px;
  min-width: 110px;
  text-align: center;
}
.card .label {
  font-size: 11px;
  color: var(--el-text-color-secondary);
  letter-spacing: 0.4px;
}
.card .value {
  font-size: 22px;
  font-weight: 600;
  margin-top: 2px;
}
.card .sub {
  font-size: 11px;
  color: var(--el-text-color-secondary);
}
.card.pass .value {
  color: #2ecc71;
}
.card.fail .value {
  color: #e74c3c;
}
.toolbar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
  margin-bottom: 12px;
}
.report-page-select {
  width: 140px;
}
.setup {
  margin-bottom: 16px;
}
.setup-title {
  font-weight: 600;
}
.notes {
  margin: 0;
  padding-left: 18px;
  font-size: 12px;
  line-height: 1.8;
  color: var(--el-text-color-regular);
}
.mono {
  font-family: 'SF Mono', Consolas, monospace;
}
.frame-name {
  margin-left: 6px;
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
  margin: 18px 0 8px;
}
.section-head h3 {
  margin: 0;
  font-size: 15px;
}
.search {
  width: 260px;
  margin-left: auto;
}
.report-note {
  margin-bottom: 12px;
}
.table {
  width: 100%;
}
.fail-text {
  color: #e74c3c;
  font-weight: 600;
}
.warn-text {
  color: #e6a23c;
}
.pass-text {
  color: #2ecc71;
}
.muted {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
.all-pass {
  margin-bottom: 8px;
}
.trends {
  margin-bottom: 16px;
}
.trend-section-head {
  align-items: flex-start;
  flex-wrap: wrap;
}
.trend-section-head .muted {
  flex: 1 1 280px;
}
.trend-section-head .el-button {
  margin-left: auto;
}
.trend-alt {
  margin: 8px 0 16px;
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
.trend-alt summary {
  cursor: pointer;
  width: fit-content;
}
.trend-alt ul {
  padding-left: 22px;
  line-height: 1.8;
}
.trend-alt li {
  overflow-wrap: anywhere;
}
.trend-alt strong {
  color: var(--el-text-color-primary);
}
.signals {
  padding: 4px 8px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.signal-row {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 12px;
}
.sig-name {
  min-width: 170px;
}
@media (max-width: 640px) {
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
    flex-wrap: wrap;
  }
  .sig-name {
    min-width: 0;
    overflow-wrap: anywhere;
  }
}
</style>
