// RC 趋势图的纯几何:比例、刻度、阶梯线/错误点坐标、悬停定位(无 DOM,可单测)。
// 视觉与 report/trends.py 的内联 SVG 图一致:viewBox 0 0 1000 250。
// 阶梯线语义:每次收到一帧,计数值保持到下一帧再跳变;缺帧间隔用虚线断开。

export const PLOT = { x0: 44, x1: 984, y0: 210, y1: 14 }
export const SAMPLE_DOT_LIMIT = 120
const DISCRETE_Y_MAX = 15
const GAP_FACTOR = 4

function niceStep(span, target) {
  if (!(span > 0)) return 1
  const raw = span / target
  const mag = 10 ** Math.floor(Math.log10(raw))
  for (const m of [1, 2, 5, 10]) {
    if (raw <= m * mag) return m * mag
  }
  return 10 * mag
}

function tickDecimals(step) {
  if (step >= 1) return 0
  if (step >= 0.1) return 1
  if (step >= 0.01) return 2
  return 3
}

function gapLimit(points) {
  const deltas = []
  for (let i = 0; i + 1 < points.length; i++) {
    const delta = points[i + 1][0] - points[i][0]
    if (delta > 0) deltas.push(delta)
  }
  if (deltas.length < 2) return Infinity
  deltas.sort((a, b) => a - b)
  // Lower median: a single huge gap must not raise the threshold itself.
  return Math.max(deltas[(deltas.length - 1) >> 1] * GAP_FACTOR, 1e-9)
}

function stepPathD(segment, xOf, yOf) {
  const parts = [
    `M ${xOf(segment[0][0]).toFixed(1)} ${yOf(segment[0][1]).toFixed(1)}`,
  ]
  let prev = segment[0][1]
  for (let i = 1; i < segment.length; i++) {
    const [t, v] = segment[i]
    parts.push(`H ${xOf(t).toFixed(1)}`)
    if (v !== prev) {
      parts.push(`V ${yOf(v).toFixed(1)}`)
      prev = v
    }
  }
  return parts.join(' ')
}

/**
 * 一张趋势图的几何。trend 形如 webapp 的 rc_trends 行:
 * { points: [[t, v, fail, cat], ...], t0, tspan, bit_max, max_valid, ... }
 */
export function rcChartGeometry(trend) {
  if (!trend || !trend.points || !trend.points.length) return null
  const { t0 } = trend
  const drawn = trend.points.slice().sort((a, b) => a[0] - b[0])
  const span = Math.max(trend.tspan || 0, 1e-9)
  let vSeen = 0
  for (const [, v] of drawn) vSeen = Math.max(vSeen, v)
  const yTop = Math.max(trend.bit_max || 15, vSeen, trend.max_valid || 0)

  const xOf = (t) => PLOT.x0 + ((t - t0) / span) * (PLOT.x1 - PLOT.x0)
  const yOf = (v) => PLOT.y0 - (v / yTop) * (PLOT.y0 - PLOT.y1)

  const xStep = niceStep(span, 6)
  const xDec = tickDecimals(xStep)
  const xTicks = []
  const n = Math.floor(span / xStep)
  for (let i = 0; i <= n; i++) {
    // 刻度位置覆盖 [t0, t0+span];标签是相对 t0 的时间
    const tRel = i * xStep
    xTicks.push({
      x: xOf(t0 + tRel),
      label: tRel.toFixed(xDec),
      anchor: i === 0 ? 'start' : i === n ? 'end' : 'middle',
    })
  }

  const yTicks = []
  if (yTop <= DISCRETE_Y_MAX) {
    // 4-bit counter: label every integer 0..bit_max (same as the report SVG).
    for (let v = 0; v <= Math.round(yTop); v++) {
      yTicks.push({ y: yOf(v), label: String(v), dense: true })
    }
  } else {
    const yStep = niceStep(yTop, 5)
    const yDec = tickDecimals(yStep)
    for (let v = 0; v <= yTop + 1e-9; v += yStep) {
      yTicks.push({ y: yOf(v), label: v.toFixed(yDec), dense: false })
    }
  }

  const limit = gapLimit(drawn)
  const segments = [[drawn[0]]]
  const gaps = []
  for (let i = 1; i < drawn.length; i++) {
    const prev = drawn[i - 1]
    const cur = drawn[i]
    if (cur[0] - prev[0] > limit) {
      gaps.push({
        x1: xOf(prev[0]),
        x2: xOf(cur[0]),
        y: yOf(prev[1]),
        dt: cur[0] - prev[0],
      })
      segments.push([cur])
    } else {
      segments[segments.length - 1].push(cur)
    }
  }
  const stepPaths =
    drawn.length > 1
      ? segments.map((segment) => stepPathD(segment, xOf, yOf))
      : []

  const failSteps = []
  for (let i = 0; i < drawn.length; i++) {
    if (!drawn[i][2]) continue
    const endT = i + 1 < drawn.length ? drawn[i + 1][0] : drawn[i][0]
    if (endT > drawn[i][0]) {
      failSteps.push({
        x1: xOf(drawn[i][0]),
        x2: xOf(endT),
        y: yOf(drawn[i][1]),
      })
    }
  }
  const errorBands = []
  let index = 0
  while (index < drawn.length) {
    if (!drawn[index][2]) {
      index += 1
      continue
    }
    const startT = drawn[index][0]
    while (index + 1 < drawn.length && drawn[index + 1][2]) index += 1
    const endT =
      index + 1 < drawn.length ? drawn[index + 1][0] : drawn[index][0]
    const bx = Math.min(xOf(startT), PLOT.x1 - 2)
    const width = Math.max(2, Math.min(PLOT.x1 - bx, xOf(endT) - bx))
    errorBands.push({ x: bx, width })
    index += 1
  }

  const sampleDots =
    drawn.length > 1 && drawn.length <= SAMPLE_DOT_LIMIT
      ? drawn
          .filter((p) => !p[2])
          .map(([t, v]) => ({ x: xOf(t), y: yOf(v), t, v }))
      : []
  const errDots = drawn
    .filter((p) => !!p[2])
    .map(([t, v, , cat]) => ({
      x: xOf(t),
      y: yOf(v),
      cat: cat || 'ERROR',
      t,
      v,
    }))

  const hasThreshold =
    trend.max_valid && 0 < trend.max_valid && trend.max_valid < yTop
  return {
    xTicks,
    yTicks,
    stepPaths,
    gaps,
    failSteps,
    errorBands,
    sampleDots,
    errDots,
    thresholdY: hasThreshold ? yOf(trend.max_valid) : null,
    thresholdLabel: hasThreshold ? `max_valid ${trend.max_valid}` : '',
    t0,
    span,
    vmax: yTop,
    singlePoint: drawn.length === 1,
    singleX: xOf(drawn[0][0]),
    singleY: yOf(drawn[0][1]),
  }
}

/** 悬停:按阶梯线语义取 t 时刻(含)之前最近的一个采样点。 */
export function rcSampleAt(points, t) {
  if (!points || !points.length) return null
  let lo = 0
  let hi = points.length - 1
  if (t < points[0][0]) return points[0]
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1
    if (points[mid][0] <= t) lo = mid
    else hi = mid - 1
  }
  return points[lo]
}

/** 悬停读数文案:信号名 · 精确时间 · 值(· 错误类别)。 */
export function rcReadout(signal, t, v, cat) {
  return `${signal} · t=${t.toFixed(4)}s · value=${v}${cat ? ` · ${cat}` : ''}`
}
