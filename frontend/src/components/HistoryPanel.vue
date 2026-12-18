<template>
  <el-card class="block" shadow="never">
    <template #header>
      <div class="card-head">
        <span>运行历史</span>
        <span class="muted">服务端最近完成的校验（内存缓存，重启后清空）</span>
      </div>
    </template>

    <el-alert v-if="error" type="warning" :closable="false" :title="error" />
    <div v-else-if="!runs.length" class="muted">还没有完成的校验。</div>

    <template v-else>
      <div class="compare-bar">
        <el-select
          v-model="leftId"
          size="small"
          filterable
          placeholder="基准运行"
          class="run-select"
        >
          <el-option
            v-for="run in runs"
            :key="'l-' + run.run_id"
            :label="runLabel(run)"
            :value="run.run_id"
          />
        </el-select>
        <span class="muted">对比</span>
        <el-select
          v-model="rightId"
          size="small"
          filterable
          placeholder="当前运行"
          class="run-select"
        >
          <el-option
            v-for="run in runs"
            :key="'r-' + run.run_id"
            :label="runLabel(run)"
            :value="run.run_id"
          />
        </el-select>
        <el-button
          size="small"
          type="primary"
          plain
          :loading="comparing"
          :disabled="!leftId || !rightId || leftId === rightId"
          @click="compare"
          >开始对比</el-button
        >
      </div>

      <div class="history-table-wrap">
        <table class="history-table">
          <thead>
            <tr>
              <th>时间</th>
              <th>trace</th>
              <th>帧数</th>
              <th>校验项</th>
              <th>通过</th>
              <th>失败</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="run in runs" :key="run.run_id">
              <td>{{ formatTime(run.created_at) }}</td>
              <td>{{ run.trace_name || run.run_id }}</td>
              <td>{{ run.frames }}</td>
              <td>{{ run.checks }}</td>
              <td :class="{ fail: run.failed > 0 }">{{ run.passed }}</td>
              <td :class="{ fail: run.failed > 0 }">{{ run.failed }}</td>
            </tr>
          </tbody>
        </table>
      </div>

      <div v-if="diff" class="compare-result">
        <div class="compare-counts">
          <span class="count fail">新增失败 {{ diff.new.length }}</span>
          <span class="count pass">已修复 {{ diff.fixed.length }}</span>
          <span class="count muted">未变化 {{ diff.unchanged.length }}</span>
        </div>
        <table
          v-if="diff.new.length || diff.fixed.length"
          class="history-table"
        >
          <thead>
            <tr>
              <th>状态</th>
              <th>trace</th>
              <th>ID</th>
              <th>通道</th>
              <th>信号</th>
              <th>算法</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in diff.new" :key="'new-' + rowKey(row)">
              <td class="fail">新增</td>
              <td>{{ row.trace }}</td>
              <td class="mono">{{ row.frame_id }}</td>
              <td>{{ row.channel }}</td>
              <td>{{ row.signal }}</td>
              <td>{{ row.algorithm }}</td>
            </tr>
            <tr v-for="row in diff.fixed" :key="'fixed-' + rowKey(row)">
              <td class="pass">已修复</td>
              <td>{{ row.trace }}</td>
              <td class="mono">{{ row.frame_id }}</td>
              <td>{{ row.channel }}</td>
              <td>{{ row.signal }}</td>
              <td>{{ row.algorithm }}</td>
            </tr>
          </tbody>
        </table>
        <div v-else class="muted">两次运行的失败集合一致。</div>
      </div>
    </template>
  </el-card>
</template>

<script setup>
import { onMounted, ref, watch } from 'vue'
import { compareRuns, fetchRuns } from '../api.js'

const props = defineProps({
  refreshKey: { type: String, default: '' },
})

const runs = ref([])
const error = ref('')
const leftId = ref('')
const rightId = ref('')
const diff = ref(null)
const comparing = ref(false)

function formatTime(value) {
  if (!value) return '-'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString('zh-CN')
}

function runLabel(run) {
  return `${formatTime(run.created_at)} · ${run.trace_name || run.run_id} · ${run.passed}/${run.checks}`
}

function rowKey(row) {
  return `${row.trace}-${row.frame_id}-${row.channel}-${row.signal}-${row.algorithm}`
}

async function load() {
  try {
    const data = await fetchRuns()
    runs.value = data.runs || []
    error.value = ''
    if (runs.value.length) {
      if (!leftId.value) leftId.value = runs.value[0].run_id
      if (!rightId.value) rightId.value = runs.value[0].run_id
    }
  } catch (err) {
    error.value = err.message
  }
}

async function compare() {
  comparing.value = true
  try {
    diff.value = await compareRuns(leftId.value, rightId.value)
    error.value = ''
  } catch (err) {
    error.value = err.message
  } finally {
    comparing.value = false
  }
}

watch(() => props.refreshKey, load)
onMounted(load)
</script>

<style scoped>
.compare-bar {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 14px;
  padding: 10px 12px;
  border: 1px solid var(--cv-border);
  border-radius: 10px;
  background: rgba(255, 255, 255, 0.012);
}

.run-select {
  width: 300px;
  max-width: 100%;
}

.history-table-wrap,
.compare-result {
  overflow-x: auto;
}

.history-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
  font-variant-numeric: tabular-nums;
}

.history-table th {
  text-align: left;
  padding: 8px 10px;
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.03em;
  color: var(--cv-muted);
  border-bottom: 1px solid var(--cv-border);
  white-space: nowrap;
}

.history-table td {
  text-align: left;
  padding: 9px 10px;
  border-bottom: 1px solid var(--el-border-color-extra-light);
  overflow-wrap: anywhere;
  color: var(--cv-text-soft);
}

.history-table tbody tr:hover td {
  background: rgba(255, 255, 255, 0.02);
}

.compare-result {
  margin-top: 16px;
  padding-top: 14px;
  border-top: 1px dashed var(--cv-border);
}

.compare-counts {
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 10px;
  font-size: 12px;
}

.count {
  display: inline-flex;
  align-items: center;
  padding: 2px 10px;
  border-radius: 999px;
  background: rgba(148, 163, 184, 0.1);
}

.count.fail,
.fail {
  color: var(--cv-danger);
}

.count.pass,
.pass {
  color: var(--cv-success);
}

.count.fail {
  background: rgba(248, 113, 113, 0.12);
}

.count.pass {
  background: rgba(52, 211, 153, 0.12);
}

@media (max-width: 720px) {
  .card-head {
    align-items: flex-start;
  }

  .card-head .muted {
    width: 100%;
    margin-left: 0;
  }

  .run-select {
    width: 100%;
  }
}
</style>
