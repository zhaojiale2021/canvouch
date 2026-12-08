<template>
  <div v-if="mode === 'manual'" class="options algorithm-form">
    <el-alert
      v-if="presetError"
      type="warning"
      :closable="false"
      :title="`算法列表加载失败：${presetError}（仍可手填配置或按 DBC 注释识别）`"
    />

    <div class="option saved-configs">
      <span class="option-label">已保存配置</span>
      <el-select
        v-model="savedName"
        :disabled="disabled"
        size="small"
        clearable
        placeholder="本机保存的配置"
        class="saved-select"
      >
        <el-option
          v-for="name in savedNames"
          :key="name"
          :label="name"
          :value="name"
        />
      </el-select>
      <el-button
        size="small"
        :disabled="!savedName || disabled"
        @click="loadSaved"
        >载入</el-button
      >
      <el-input
        v-model="saveName"
        :disabled="disabled"
        size="small"
        placeholder="配置名"
        class="save-name"
      />
      <el-button
        size="small"
        :disabled="!saveName || disabled"
        @click="saveCurrent"
        >保存</el-button
      >
      <el-button
        size="small"
        type="danger"
        plain
        :disabled="!savedName || disabled"
        @click="removeSaved"
        >删除</el-button
      >
    </div>

    <div class="option">
      <span class="option-label">算法</span>
      <el-select
        v-model="form.preset"
        :disabled="disabled"
        clearable
        filterable
        class="algo-select"
        placeholder="不指定（只校验 RC）"
      >
        <el-option label="不指定（只校验 RC）" value="" />
        <el-option
          v-for="item in presets"
          :key="item.name"
          :label="item.name"
          :value="item.name"
        >
          <span class="mono">{{ item.name }}</span>
          <el-tag
            size="small"
            class="opt-tag"
            :type="item.validated ? 'success' : 'info'"
          >
            {{ item.validated ? '已验证' : '未验证' }}
          </el-tag>
        </el-option>
      </el-select>
      <span class="muted">未验证 = 开发阶段未用真实 trace 跑通过</span>
    </div>

    <div class="option">
      <span class="option-label">开关</span>
      <el-checkbox v-model="form.byteSwap" :disabled="disabled"
        >字节交换（Profile 5）</el-checkbox
      >
      <el-checkbox v-model="form.autoClassify" :disabled="disabled"
        >按 DBC 注释识别算法</el-checkbox
      >
      <el-checkbox v-model="form.profileByWidth" :disabled="disabled"
        >按 CRC 宽度选 E2E Profile</el-checkbox
      >
      <el-checkbox v-model="form.dbcMerge" :disabled="disabled"
        >合并所有 DBC</el-checkbox
      >
    </div>

    <div class="option">
      <span class="option-label">CRC 范围</span>
      <el-radio-group
        v-model="form.rangeMode"
        :disabled="disabled"
        size="small"
      >
        <el-radio-button value="exclude_crc">排除 CRC 字节</el-radio-button>
        <el-radio-button value="full_payload">整帧</el-radio-button>
        <el-radio-button value="custom_range">自定义</el-radio-button>
      </el-radio-group>
      <template v-if="form.rangeMode === 'custom_range'">
        <el-input-number
          v-model="form.rangeStart"
          :disabled="disabled"
          :min="0"
          :max="64"
          size="small"
          controls-position="right"
        />
        <span class="muted">..</span>
        <el-input-number
          v-model="form.rangeEnd"
          :disabled="disabled"
          :min="-1"
          :max="64"
          size="small"
          controls-position="right"
        />
        <span class="muted">末字节（-1 = 帧尾）</span>
      </template>
    </div>

    <div class="option">
      <span class="option-label">DataID</span>
      <el-select
        v-model="form.dataidPosition"
        :disabled="disabled"
        size="small"
        class="small-select"
      >
        <el-option label="前置 prepend" value="prepend" />
        <el-option label="后置 append" value="append" />
      </el-select>
      <el-select
        v-model="form.dataidByteOrder"
        :disabled="disabled"
        size="small"
        class="small-select"
      >
        <el-option label="低字节在前 lo_hi" value="lo_hi" />
        <el-option label="高字节在前 hi_lo" value="hi_lo" />
      </el-select>
    </div>

    <div class="option">
      <span class="option-label">RC 上限</span>
      <el-input-number
        v-model="form.rcMaxValid"
        :disabled="disabled"
        :min="0"
        :max="255"
        size="small"
        controls-position="right"
      />
      <span class="muted">留空 = 按计数器位宽自动（2^N - 1）</span>
    </div>

    <el-collapse class="advanced">
      <el-collapse-item
        title="高级：帧过滤 / 信号正则 / DataID 细节"
        name="advanced"
      >
        <div class="options">
          <div class="option">
            <span class="option-label">帧 ID</span>
            <el-input
              v-model="form.frameIds"
              :disabled="disabled"
              placeholder="0x143, 0x299（留空 = 全部）"
            />
          </div>
          <div class="option">
            <span class="option-label">Checksum 正则</span>
            <el-input
              v-model="form.checksumPattern"
              :disabled="disabled"
              placeholder="留空 = 内置命名规则"
            />
          </div>
          <div class="option">
            <span class="option-label">RC 正则</span>
            <el-input
              v-model="form.rcPattern"
              :disabled="disabled"
              placeholder="留空 = 内置命名规则"
            />
          </div>
          <div class="option">
            <span class="option-label">DataID sheet</span>
            <el-input
              v-model="form.dataidSheet"
              :disabled="disabled"
              placeholder="xlsx 工作表名（留空 = 自动匹配）"
            />
          </div>
          <div class="option">
            <span class="option-label">DataID 映射</span>
            <el-input
              v-model="form.dataidMapping"
              :disabled="disabled"
              placeholder="如 hi_lo_two_cols（留空 = 默认）"
            />
          </div>
          <div class="option">
            <span class="option-label">DataID 默认值</span>
            <el-input
              v-model="form.dataidDefault"
              :disabled="disabled"
              placeholder="如 0x0000（留空 = 不使用）"
            />
          </div>
          <div class="option option-column">
            <span class="option-label">高级配置 JSON</span>
            <el-input
              v-model="advancedJson"
              :disabled="disabled"
              type="textarea"
              :rows="6"
              class="advanced-json"
              placeholder="可直接填写 CLI 配置片段：crc.custom / crc.overrides / crc.profiles / crc.range_overrides / crc.message_profiles / crc.skip / rc 等；路径项由服务端按上传文件生成"
            />
            <span class="muted"
              >留空 =
              只使用上方表单；填写的键会深度合并并覆盖表单生成的值。</span
            >
            <el-alert
              v-if="advancedError"
              type="error"
              :closable="false"
              :title="advancedError"
              class="advanced-error"
            />
          </div>
        </div>
      </el-collapse-item>
    </el-collapse>
  </div>
</template>

<script setup>
import { computed, reactive, ref, watch } from 'vue'
import {
  buildManualConfig,
  deleteNamedConfig,
  mergeAdvancedConfig,
  readSavedConfigs,
  saveNamedConfig,
} from '../manualConfig.js'

defineProps({
  mode: { type: String, required: true },
  presets: { type: Array, default: () => [] },
  presetError: { type: String, default: '' },
  disabled: { type: Boolean, default: false },
})

const emit = defineEmits(['update:config', 'update:invalid'])

const form = reactive({
  preset: '',
  byteSwap: false,
  autoClassify: false,
  profileByWidth: false,
  dbcMerge: false,
  rangeMode: 'exclude_crc',
  rangeStart: 0,
  rangeEnd: -1,
  dataidPosition: 'prepend',
  dataidByteOrder: 'lo_hi',
  dataidSheet: '',
  dataidMapping: '',
  dataidDefault: '',
  rcMaxValid: null,
  frameIds: '',
  checksumPattern: '',
  rcPattern: '',
})

// 高级配置是 CLI 配置的 JSON 片段；路径项仍由服务端按上传文件生成。
const advancedJson = ref('')
const advancedError = ref('')
const storage = globalThis.localStorage
const savedConfigs = ref(readSavedConfigs(storage))
const savedNames = computed(() => Object.keys(savedConfigs.value).sort())
const savedName = ref('')
const saveName = ref('')

function loadSaved() {
  const snapshot = savedConfigs.value[savedName.value]
  if (!snapshot) return
  Object.assign(form, snapshot.form || {})
  advancedJson.value = snapshot.advancedJson || ''
}

function saveCurrent() {
  const snapshot = { form: { ...form }, advancedJson: advancedJson.value }
  savedConfigs.value = saveNamedConfig(storage, saveName.value, snapshot)
  savedName.value = saveName.value.trim()
}

function removeSaved() {
  savedConfigs.value = deleteNamedConfig(storage, savedName.value)
  savedName.value = ''
}

watch(
  [form, advancedJson],
  ([state, text]) => {
    const { config, error } = mergeAdvancedConfig(
      buildManualConfig(state),
      text,
    )
    advancedError.value = error
    emit('update:invalid', Boolean(error))
    if (!error) emit('update:config', config)
  },
  { deep: true, immediate: true },
)
</script>

<style scoped>
.algorithm-form {
  margin-bottom: 22px;
  padding-bottom: 18px;
  border-bottom: 1px solid var(--el-border-color-lighter);
}
.algo-select {
  width: 280px;
}
.small-select {
  width: 150px;
}
.opt-tag {
  float: right;
  margin-left: 10px;
}
.advanced {
  margin-top: 2px;
}
.saved-configs {
  flex-wrap: wrap;
}
.saved-select {
  width: 190px;
}
.save-name {
  width: 140px;
}
.option-column {
  flex-direction: column;
  align-items: stretch;
  gap: 6px;
}
.advanced-json {
  width: 100%;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}
.advanced-error {
  margin-top: 4px;
}
</style>
