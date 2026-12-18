<template>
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
            d="M9 4h6M10 4v5.2L5.4 17.6A2 2 0 0 0 7.2 20h9.6a2 2 0 0 0 1.8-2.4L14 9.2V4"
            stroke="currentColor"
            stroke-width="1.8"
            stroke-linecap="round"
            stroke-linejoin="round"
          />
          <path
            d="M7.5 14.5h9"
            stroke="currentColor"
            stroke-width="1.8"
            stroke-linecap="round"
          />
        </svg>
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

// 与后端 _layout() 同口径:空 range_mode 表示继承全局配置;end=-1 表示到
// payload 末尾。之前模板引用了未定义的 rangeLabel,Range 一格一直是空白。
const rangeLabel = computed(() => {
  const profile = selectedProfile.value
  if (!profile) return '—'
  if (!profile.range_mode) return 'inherit'
  const end = profile.range_end === -1 ? 'end of payload' : profile.range_end
  return `${profile.range_mode} ${profile.range_start}..${end}`
})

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

const payloadData = computed(() => bytes.value.map(byteHex).join(' '))

function parseDataid(value) {
  const text = String(value || '').trim()
  if (!text) return null
  const number = Number.parseInt(text.replace(/^0x/i, ''), 16)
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
    // 前端接受逗号/分号等分隔符,后端只认空白分隔的十六进制,统一归一化后再发。
    data: payloadData.value,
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
.profile-gallery {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(156px, 1fr));
  gap: 8px;
  margin-bottom: 18px;
}

.profile-chip {
  display: flex;
  flex-direction: column;
  gap: 3px;
  padding: 9px 11px;
  border: 1px solid var(--cv-border);
  border-radius: var(--cv-radius);
  background: var(--cv-surface-2);
  color: var(--cv-text);
  cursor: pointer;
  text-align: left;
  transition:
    border-color 0.15s ease,
    background 0.15s ease;
}

.profile-chip:hover {
  border-color: var(--cv-border-strong);
  background: var(--cv-surface-3);
}

.profile-chip:focus-visible {
  outline: 2px solid var(--cv-accent);
  outline-offset: 1px;
}

.profile-chip.active {
  border-color: var(--cv-accent);
  background: var(--cv-accent-soft);
}

.profile-chip strong {
  font-size: 13px;
  font-weight: 600;
}

.profile-chip span {
  font-size: 11px;
  color: var(--cv-muted);
  font-family: var(--font-mono);
}

.lab-form :deep(.el-form-item) {
  margin-bottom: 14px;
}

.lab-form :deep(.el-form-item__label) {
  color: var(--cv-text-soft);
  font-size: 13px;
}

.lab-form :deep(.el-input__inner) {
  font-family: var(--font-mono);
  font-size: 13px;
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
  margin: 4px 0 18px;
}

.pdu-wrap {
  margin-bottom: 16px;
  padding: 12px 0 0;
  border-top: 1px solid var(--cv-border);
}

.pdu-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 10px;
  font-size: 12px;
  color: var(--cv-text-soft);
}

.legend {
  display: flex;
  align-items: center;
  gap: 6px;
  color: var(--cv-muted);
  font-size: 11px;
}

.legend-dot {
  width: 9px;
  height: 9px;
  border-radius: 2px;
  display: inline-block;
  margin-left: 8px;
}

.legend-dot.crc {
  background: var(--cv-danger);
}

.legend-dot.len {
  background: var(--cv-warning);
}

.legend-dot.did {
  background: var(--cv-data);
}

.pdu-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(88px, 1fr));
  gap: 8px;
}

.pdu-byte {
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 4px 6px;
  border: 1px solid var(--cv-border);
  border-radius: var(--cv-radius-sm);
  background: var(--cv-surface);
  transition:
    border-color 0.15s ease,
    background 0.15s ease;
}

.pdu-byte :deep(.el-input__wrapper) {
  padding: 0 4px;
  background: transparent;
  box-shadow: none;
}

.pdu-byte :deep(.el-input__inner) {
  text-align: center;
  font-family: var(--font-mono);
  font-size: 13px;
  color: var(--cv-text);
}

.pdu-byte.crc {
  border-color: var(--cv-danger-border);
  background: var(--cv-danger-soft);
}

.pdu-byte.len {
  border-color: var(--cv-warning-border);
  background: var(--cv-warning-soft);
}

.pdu-byte.did {
  border-color: var(--cv-data-border);
  background: var(--cv-data-soft);
}

.pdu-index {
  color: var(--cv-muted);
  font-size: 11px;
  font-family: var(--font-mono);
  min-width: 18px;
  text-align: right;
}

.layout-table {
  margin-bottom: 16px;
}

.layout-table :deep(.el-descriptions__body) {
  background: transparent;
}

.layout-table :deep(.el-descriptions__table) {
  border-color: var(--cv-border);
}

.layout-table
  :deep(
    .el-descriptions__body
      .el-descriptions__table.is-bordered
      .el-descriptions__cell
  ) {
  border-color: var(--cv-border);
  padding: 8px 12px;
}

.layout-table :deep(.el-descriptions__label) {
  color: var(--cv-muted);
  font-size: 12px;
  font-weight: 500;
  background: var(--cv-surface-2);
}

.layout-table :deep(.el-descriptions__content) {
  color: var(--cv-text-soft);
  font-size: 12px;
  font-family: var(--font-mono);
}

.lab-result {
  margin-top: 16px;
  padding-top: 16px;
  border-top: 1px solid var(--cv-border);
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.result-line {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.result-line > .muted {
  flex: 0 0 56px;
}

.result-line code {
  font-family: var(--font-mono);
  word-break: break-all;
  background: var(--cv-surface-2);
  border: 1px solid var(--cv-border);
  border-radius: var(--cv-radius-sm);
  padding: 3px 8px;
  color: var(--cv-text-soft);
  font-size: 12px;
}

.steps {
  font-family: var(--font-mono);
  font-size: 12px;
}

.steps summary {
  cursor: pointer;
  color: var(--cv-accent-strong);
}

.steps-scroll {
  max-height: 280px;
  overflow: auto;
  margin-top: 8px;
  border: 1px solid var(--cv-border);
  border-radius: var(--cv-radius);
}

.steps table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
}

.steps th {
  position: sticky;
  top: 0;
  background: var(--cv-surface-2);
  color: var(--cv-muted);
  font-weight: 600;
  font-size: 11px;
  z-index: 1;
}

.steps th,
.steps td {
  border-bottom: 1px solid var(--cv-border);
  padding: 5px 8px;
  text-align: left;
}

.mono {
  font-family: var(--font-mono);
}

@media (max-width: 720px) {
  .card-head {
    align-items: flex-start;
  }

  .card-head .muted {
    width: 100%;
    margin-left: 0;
  }

  .offset-input {
    margin-left: 0;
  }
}
</style>
