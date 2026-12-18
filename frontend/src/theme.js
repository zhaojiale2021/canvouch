// 主题:默认暗色,用户选择保存在 localStorage;index.html 在首屏前先写
// data-theme,避免亮色闪烁。

export const THEME_KEY = 'canvouch-theme'
export const DEFAULT_THEME = 'dark'

export function normalizeTheme(value) {
  return value === 'light' ? 'light' : 'dark'
}

export function readTheme() {
  if (typeof document !== 'undefined' && document.documentElement) {
    const attr = document.documentElement.dataset.theme
    if (attr === 'light' || attr === 'dark') return attr
  }
  try {
    if (typeof localStorage !== 'undefined') {
      const stored = localStorage.getItem(THEME_KEY)
      if (stored === 'light' || stored === 'dark') return stored
    }
  } catch {
    // 隐私模式 / file:// 下 localStorage 可能抛错,回退到默认主题。
  }
  return DEFAULT_THEME
}

export function writeTheme(value) {
  const theme = normalizeTheme(value)
  if (typeof document !== 'undefined' && document.documentElement) {
    document.documentElement.dataset.theme = theme
  }
  try {
    if (typeof localStorage !== 'undefined') {
      localStorage.setItem(THEME_KEY, theme)
    }
  } catch {
    // 存不下只影响下次打开,当前页仍切换成功。
  }
  return theme
}
