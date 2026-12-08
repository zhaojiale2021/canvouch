// 手动上传模式的纯逻辑:把页面表单转成与 CLI 相同的 config JSON。
// 这里只生成算法/范围/DataID/filter 等配置项;DBC、trace、DataID 的路径
// 由服务端按上传目录写入,前端永远不提交路径。

/** 解析 "0x143, 299  0x300" → ["0x143", "299", "0x300"]。 */
export function parseFrameIds(text) {
  return String(text || '')
    .split(/[\s,;]+/)
    .map((token) => token.trim())
    .filter(Boolean)
}

function hasValue(value) {
  return value !== null && value !== undefined && value !== ''
}

/**
 * @param {object} state 页面表单状态
 * @returns {object} 可直接作为 POST /api/verify-manual 的 `config` 字段
 */
export function buildManualConfig(state = {}) {
  const config = {
    crc: {
      byte_swap: Boolean(state.byteSwap),
      auto_classify: Boolean(state.autoClassify),
      profile_by_width: Boolean(state.profileByWidth),
    },
    range: {
      mode: state.rangeMode || 'exclude_crc',
      start_byte: Number(state.rangeStart ?? 0),
      end_byte: Number(state.rangeEnd ?? -1),
    },
    dataid: {
      position: state.dataidPosition || 'prepend',
      byte_order: state.dataidByteOrder || 'lo_hi',
    },
  }

  if (state.preset) config.crc.preset = state.preset
  if (state.dbcMerge) config.dbc_merge = true

  if (state.dataidSheet) config.dataid.sheet = state.dataidSheet
  if (state.dataidMapping) config.dataid.mapping = state.dataidMapping
  if (hasValue(state.dataidDefault)) config.dataid.default = state.dataidDefault

  const frameIds = parseFrameIds(state.frameIds)
  if (frameIds.length) config.filter = { frame_ids: frameIds }

  if (hasValue(state.rcMaxValid))
    config.rc = { max_valid: Number(state.rcMaxValid) }

  if (state.checksumPattern)
    config.signals = { checksum_pattern: state.checksumPattern }
  if (state.rcPattern) {
    config.signals = { ...(config.signals || {}), rc_pattern: state.rcPattern }
  }
  return config
}

/** 手动模式能否点「开始校验」。 */
export function manualCanRun({ dbcFiles, traceFile, running, invalid }) {
  return Boolean(
    dbcFiles && dbcFiles.length && traceFile && !running && !invalid,
  )
}

function isPlainObject(value) {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value)
}

/** 深度合并：对象递归合并，数组/标量由高级配置整体覆盖。 */
export function deepMerge(base, extra) {
  const result = { ...(base || {}) }
  for (const [key, value] of Object.entries(extra || {})) {
    result[key] =
      isPlainObject(value) && isPlainObject(result[key])
        ? deepMerge(result[key], value)
        : value
  }
  return result
}

/**
 * 把「高级配置」JSON 覆盖到页面表单生成的 config 上。
 * 解析失败时返回 error，调用方不应发起校验（避免用旧配置静默运行）。
 */
export function mergeAdvancedConfig(config, text) {
  if (!text || !String(text).trim()) return { config, error: '' }
  let extra
  try {
    extra = JSON.parse(text)
  } catch (err) {
    return { config, error: `高级配置 JSON 解析失败：${err.message}` }
  }
  if (!isPlainObject(extra)) {
    return { config, error: '高级配置必须是 JSON 对象（不能是数组或标量）' }
  }
  return { config: deepMerge(config, extra), error: '' }
}

export const MANUAL_CONFIGS_KEY = 'canvouch.manual.configs.v1'

/** 读取浏览器里保存的手动配置；localStorage 不可用时返回空对象。 */
export function readSavedConfigs(storage) {
  try {
    const raw = storage && storage.getItem(MANUAL_CONFIGS_KEY)
    const parsed = raw ? JSON.parse(raw) : {}
    return isPlainObject(parsed) ? parsed : {}
  } catch {
    return {}
  }
}

export function saveNamedConfig(storage, name, state) {
  const trimmed = String(name || '').trim()
  const saved = readSavedConfigs(storage)
  if (!trimmed) return saved
  saved[trimmed] = state
  try {
    storage.setItem(MANUAL_CONFIGS_KEY, JSON.stringify(saved))
  } catch {
    // 隐私模式/配额不足时忽略：本次会话仍可用。
  }
  return saved
}

export function deleteNamedConfig(storage, name) {
  const saved = readSavedConfigs(storage)
  if (String(name || '') in saved) {
    delete saved[name]
    try {
      storage.setItem(MANUAL_CONFIGS_KEY, JSON.stringify(saved))
    } catch {
      // 同上。
    }
  }
  return saved
}

/** 结果标题里的项目名:手动模式显示为「手动配置」。 */
export function resultProjectLabel(projectId) {
  return projectId === 'manual' ? '手动配置' : projectId
}
