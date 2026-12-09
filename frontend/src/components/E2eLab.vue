<template>
  <el-card class="block" shadow="never">
    <template #header>
      <div class="card-head">
        <span class="step">LAB</span>
        <span>E2E 实验室</span>
        <span class="muted"
          >粘贴一帧 PDU，按 AUTOSAR Profile 计算/校验
          CRC；计算全部走后端引擎</span
        >
      </div>
    </template>

    <el-alert
      v-if="error"
      type="error"
      :closable="false"
      class="block"
      :title="error"
    />

    <div class="profile-gallery">
      <button
        v-for="p in profiles"
        :key="p.key"
        type="button"
        class="profile-chip"
        :class="{ active: p.key === profileKey }"
        @click="selectProfile(p.key)"
      >
        <strong>{{ p.name }}</strong>
        <span>{{ p.crc_width }}-bit · {{ p.preset }}</span>
      </button>
    </div>

    <el-form label-width="96px" class="lab-form">
      <el-form-item label="Profile">
        <el-select v-model="profileKey" class="grow" @change="onProfileChange">
          <el-option
            v-for="p in profiles"
            :key="p.key"
            :label="`${p.name} — ${p.preset}`"
            :value="p.key"
          />
        </el-select>
        <el-input-number
          v-model="crcOffset"
          :min="0"
          :max="63"
          controls-position="right"
          class="offset-input"
        />
        <span class="muted">CRC 字节偏移</span>
      </el-form-item>

      <el-form-item label="DataID">
        <el-input
          v-model="dataidHex"
          placeholder="可选，例如 0x1234；P04/P07/P08 的显式 DataID 在数据里"
          class="grow"
        />
      </el-form-item>

      <el-form-item v-if="needsList" label="DataIDList">
        <el-input
          v-model="dataidListHex"
          placeholder="16 字节十六进制，例如 000102…0F"
          class="grow"
        />
      </el-form-item>

      <el-form-item label="数据">
        <el-input
          v-model="dataHex"
          type="textarea"
          :rows="3"
          placeholder="粘贴十六进制 PDU，例如 00 10 00 00 0A 0B 0C 0D 00…"
          class="grow mono"
        />
      </el-form-item>
    </el-form>

    <div class="lab-actions">
      <el-button
        type="primary"
        :loading="busy"
        :disabled="!canRun"
        @click="run('protect')"
        >计算保护</el-button
      >
      <el-button :loading="busy" :disabled="!canRun" @click="run('verify')"
        >校验</el-button
      >
      <span v-if="selectedProfile" class="muted">
        {{ selectedProfile.name }} · {{ selectedProfile.preset }} · DataID
        {{ selectedProfile.dataid_position || '—' }}
      </span>
    </div>

    <div v-if="bytes.length" class="pdu-wrap">
      <div class="pdu-head">
        <span>PDU（每个字节可编辑）</span>
        <span class="legend">
          <span class="legend-dot crc"></span>CRC
          <span class="legend-dot len"></span>Length
          <span class="legend-dot did"></span>DataID
        </span>
      </div>
      <div class="pdu-grid">
        <div
          v-for="(byte, index) in bytes"
          :key="index"
          class="pdu-byte"
          :class="roles[index]"
        >
          <span class="pdu-index">{{
            index.toString(16).padStart(2, '0')
          }}</span>
          <el-input
            size="small"
            maxlength="2"
            :model-value="byteHex(byte)"
            @change="setByte(index, $event)"
          />
        </div>
      </div>
    </div>

    <el-descriptions
      v-if="selectedProfile"
      :column="2"
      border
      size="small"
      class="layout-table"
    >
      <el-descriptions-item label="CRC">
        {{ selectedProfile.crc_width }}-bit · offset {{ crcOffset }} ·
        {{ selectedProfile.preset }}
      </el-descriptions-item>
      <el-descriptions-item label="Range">
        {{ rangeLabel }}
      </el-descriptions-item>
      <el-descriptions-item label="DataID">
        {{ selectedProfile.dataid_mode || 'both' }} ·
        {{ selectedProfile.dataid_position }}
      </el-descriptions-item>
      <el-descriptions-item label="Header fields">
        length {{ formatField(selectedProfile.length_field) }} · DataID
        {{ formatField(selectedProfile.dataid_field) }} · nibble
        {{
          selectedProfile.dataid_nibble_offset >= 0
            ? selectedProfile.dataid_nibble_offset
            : '—'
        }}
      </el-descriptions-item>
    </el-descriptions>

    <div v-if="result" class="lab-result">
      <el-alert
        v-if="result.action === 'verify'"
        :type="result.passed ? 'success' : 'error'"
        :closable="false"
        :title="`${result.passed ? 'PASS' : 'FAIL'} · ${result.e2e_status || '—'}`"
      >
        <span v-if="result.detail">{{ result.detail }}</span>
      </el-alert>

      <div class="result-line">
        <span class="muted">输入</span>
        <code>{{ result.input_hex }}</code>
      </div>
      <div class="result-line">
        <span class="muted">输出</span>
        <code>{{ result.output_hex }}</code>
        <el-button size="small" @click="useOutput">填入输入</el-button>
      </div>
      <div v-if="result.expected !== null" class="result-line">
        <span class="muted">CRC</span>
        <span
          >expected 0x{{ result.expected.toString(16).toUpperCase() }} · actual
          0x{{ result.actual.toString(16).toUpperCase() }}</span
        >
      </div>
      <div
        v-for="group in result.groups"
        :key="group.signal"
        class="result-line"
      >
        <span class="muted">{{ group.signal }}</span>
        <span>{{ group.algorithm }} → {{ group.hex }}</span>
      </div>

      <details v-if="result.steps.length" class="steps">
        <summary>CRC 逐步计算（{{ result.steps.length }} 步）</summary>
        <div class="steps-scroll">
          <table>
            <thead>
              <tr>
                <th>#</th>
                <th>步骤</th>
                <th>寄存器</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(step, index) in result.steps" :key="index">
                <td>{{ index }}</td>
                <td class="mono">{{ step.label }}</td>
                <td class="mono">
                  0x{{ step.crc.toString(16).toUpperCase() }}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </details>
    </div>
  </el-card>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { fetchE2EProfiles, runE2ELab } from '../api.js'

const profiles = ref([])
const profileKey = ref('p04')
const crcOffset = ref(8)
const dataHex = ref('00 10 00 00 0A 0B 0C 0D 00 00 00 00 00 00 00 00')
const dataidHex = ref('')
const dataidListHex = ref('000102030405060708090A0B0C0D0E0F')
const result = ref(null)
const error = ref('')
const busy = ref(false)
// 请求代次:切换 profile / 重新提交后,旧请求的结果不得回填到新表单。
let runSeq = 0

const selectedProfile = computed(
  () =>
    profiles.value.find((profile) => profile.key === profileKey.value) || null,
)
const needsList = computed(() => ['p02', 'p22'].includes(profileKey.value))
const bytes = computed(() => parseBytes(dataHex.value))
const canRun = computed(() => bytes.value.length > 0 && !busy.value)

function parseBytes(value) {
  const cleaned = (value || '').replace(/0x/gi, '').replace(/[\s,;:_-]/g, '')
  if (!cleaned || cleaned.length % 2 !== 0 || /[^0-9a-f]/i.test(cleaned)) {
    return []
  }
  const out = []
  for (let i = 0; i < cleaned.length; i += 2) {
    out.push(parseInt(cleaned.slice(i, i + 2), 16))
  }
  return out
}

function byteHex(byte) {
  return byte.toString(16).padStart(2, '0').toUpperCase()
}

function setByte(index, raw) {
  const value = String(raw || '').trim()
  if (!/^[0-9a-f]{1,2}$/i.test(value)) return
  const next = [...bytes.value]
  next[index] = parseInt(value, 16)
  dataHex.value = next.map(byteHex).join(' ')
}

function selectProfile(key) {
  profileKey.value = key
  onProfileChange()
}

function onProfileChange() {
  runSeq += 1
  busy.value = false
  const profile = selectedProfile.value
  if (profile) crcOffset.value = profile.header_crc_offset
  result.value = null
}

function formatField(field) {
  return field ? `${field[0]}/${field[1]}B` : '—'
}

const previewLayout = computed(() => {
  const profile = selectedProfile.value
  if (!profile) return null
  const headerStart = crcOffset.value - profile.header_crc_offset
  const layout = {
    crc_bytes: [
      crcOffset.value,
      crcOffset.value + Math.ceil(profile.crc_width / 8),
    ],
    length_field: null,
    dataid_field: null,
    dataid_nibble_byte: null,
  }
  if (headerStart >= 0) {
    if (profile.length_field) {
      layout.length_field = [
        headerStart + profile.length_field[0],
        headerStart + profile.length_field[0] + profile.length_field[1],
      ]
    }
    if (profile.dataid_field) {
      layout.dataid_field = [
        headerStart + profile.dataid_field[0],
        headerStart + profile.dataid_field[0] + profile.dataid_field[1],
      ]
    }
    if (profile.dataid_nibble_offset >= 0) {
      layout.dataid_nibble_byte = headerStart + profile.dataid_nibble_offset
    }
  }
  return layout
})

const roles = computed(() => {
  const layout = result.value?.layout || previewLayout.value
  const out = Array(bytes.value.length).fill('')
  if (!layout) return out
  const mark = (range, name) => {
    if (!range) return
    const [start, end] = range
    for (let i = start; i < end && i < out.length; i += 1) {
      out[i] = out[i] ? `${out[i]} ${name}` : name
    }
  }
  mark(layout.crc_bytes, 'crc')
  mark(layout.length_field, 'len')
  mark(layout.dataid_field, 'did')
  if (layout.dataid_nibble_byte !== null && layout.dataid_nibble_byte >= 0) {
    const i = layout.dataid_nibble_byte
    if (i < out.length) out[i] = out[i] ? `${out[i]} did` : 'did'
  }
  return out
})

function parseDataid(value) {
  const text = String(value || '').trim()
  if (!text) return null
  const number = Number.parseInt(
    text.startsWith('0x') ? text.slice(2) : text,
    16,
  )
  return Number.isNaN(number) ? null : number
}

function parseList(value) {
  const bytesValue = parseBytes(value)
  return bytesValue.length === 16 ? bytesValue : null
}

async function run(action) {
  error.value = ''
  result.value = null
  const payload = {
    profile: profileKey.value,
    data: dataHex.value,
    action,
    dataid: parseDataid(dataidHex.value),
    crc_offset: crcOffset.value,
  }
  if (needsList.value) {
    const list = parseList(dataidListHex.value)
    if (!list) {
      error.value = 'DataIDList 必须是 16 字节十六进制'
      return
    }
    payload.dataid_list = list
  }
  busy.value = true
  const seq = ++runSeq
  try {
    const next = await runE2ELab(payload)
    if (seq !== runSeq) return
    result.value = next
  } catch (err) {
    if (seq !== runSeq) return
    error.value = err.message
    ElMessage.error(err.message)
  } finally {
    if (seq === runSeq) busy.value = false
  }
}

function useOutput() {
  if (result.value) dataHex.value = result.value.output_hex
}

onMounted(async () => {
  try {
    const data = await fetchE2EProfiles()
    profiles.value = data.profiles
    onProfileChange()
  } catch (err) {
    error.value = `E2E Profile 加载失败：${err.message}`
  }
})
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
  padding: 0 8px;
  height: 20px;
  border-radius: 10px;
  font-size: 11px;
  background: var(--el-color-primary);
  color: #fff;
  letter-spacing: 1px;
}
.profile-gallery {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 14px;
}
.profile-chip {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 8px 10px;
  border: 1px solid var(--el-border-color);
  border-radius: 6px;
  background: transparent;
  color: var(--el-text-color-primary);
  cursor: pointer;
  text-align: left;
}
.profile-chip.active {
  border-color: var(--el-color-primary);
  background: var(--el-color-primary-light-9);
}
.profile-chip span {
  font-size: 12px;
  color: var(--el-text-color-secondary);
}
.lab-form :deep(.el-form-item) {
  margin-bottom: 12px;
}
.grow {
  flex: 1;
}
.offset-input {
  width: 100px;
  margin-left: 8px;
}
.lab-actions {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  margin: 4px 0 16px;
}
.pdu-wrap {
  margin-bottom: 16px;
}
.pdu-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 6px;
}
.legend {
  display: flex;
  align-items: center;
  gap: 6px;
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
.legend-dot {
  width: 10px;
  height: 10px;
  border-radius: 2px;
  display: inline-block;
  margin-left: 8px;
}
.legend-dot.crc {
  background: #f56c6c;
}
.legend-dot.len {
  background: #e6a23c;
}
.legend-dot.did {
  background: #409eff;
}
.pdu-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(84px, 1fr));
  gap: 6px;
}
.pdu-byte {
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 4px;
  border: 1px solid var(--el-border-color);
  border-radius: 4px;
}
.pdu-byte.crc {
  border-color: #f56c6c;
  background: rgba(245, 108, 108, 0.08);
}
.pdu-byte.len {
  border-color: #e6a23c;
  background: rgba(230, 162, 60, 0.08);
}
.pdu-byte.did {
  border-color: #409eff;
  background: rgba(64, 158, 255, 0.08);
}
.pdu-index {
  color: var(--el-text-color-secondary);
  font-size: 11px;
  min-width: 18px;
}
.mono {
  font-family: var(--el-font-family-mono, monospace);
}
.layout-table {
  margin-bottom: 16px;
}
.lab-result {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.result-line {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.result-line code,
.steps {
  font-family: var(--el-font-family-mono, monospace);
  word-break: break-all;
}
.steps summary {
  cursor: pointer;
  color: var(--el-color-primary);
}
.steps-scroll {
  max-height: 260px;
  overflow: auto;
  margin-top: 6px;
}
.steps table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
}
.steps th,
.steps td {
  border-bottom: 1px solid var(--el-border-color-lighter);
  padding: 3px 6px;
  text-align: left;
}
</style>
