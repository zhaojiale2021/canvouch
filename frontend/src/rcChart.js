// RC 趋势图的纯几何:比例、刻度、阶梯线/错误点坐标、悬停定位(无 DOM,可单测)。
// 视觉与 report/trends.py 的内联 SVG 图一致:viewBox 0 0 1000 250。
// 阶梯线语义:每次收到一帧,计数值保持到下一帧再跳变;缺帧间隔用虚线断开。
// 横轴刻度标签使用实际时间戳(而不是相对 t0 的偏移)。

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

/** 时间刻度标签:实际时间戳;epoch 级时间戳在亚秒步长下保留 3 位小数。 */
export function formatTimeTick(t, step) {
  let decimals = tickDecimals(step)
  if (Math.abs(t) >= 1e5) {
    decimals = Math.max(decimals, step < 1 ? 3 : 0)
  }
  return t.toFixed(decimals)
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

function resolveDomain(trend, points, view) {
  const dataStart = Number.isFinite(trend.t0) ? trend.t0 : points[0][0]
  const dataEnd = Number.isFinite(trend.tspan)
    ? dataStart + trend.tspan
    : points[points.length - 1][0]
  let start = dataStart
  let end = dataEnd
  if (
    view &&
    Number.isFinite(view.start) &&
    Number.isFinite(view.end) &&
    view.end > view.start
  ) {
    const clampedStart = Math.max(dataStart, Math.min(view.start, dataEnd))
    const clampedEnd = Math.min(dataEnd, Math.max(view.end, clampedStart))
    if (clampedEnd > clampedStart) {
      start = clampedStart
      end = clampedEnd
    }
  }
  return { start, end }
}

/**
 * 一张趋势图的几何。trend 形如 webapp 的 rc_trends 行:
 * { points: [[t, v, fail, cat], ...], t0, tspan, bit_max, max_valid, ... }
 * view 可选 { start, end }:局部放大后的绝对时间范围;缺省显示全范围。
 */
export function rcChartGeometry(trend, view = null) {
  if (!trend || !trend.points || !trend.points.length) return null
  const allPoints = trend.points.slice().sort((a, b) => a[0] - b[0])
  const { start: domainStart, end: domainEnd } = resolveDomain(
    trend,
    allPoints,
    view,
  )
  const span = Math.max(domainEnd - domainStart, 1e-9)
  const t0 = domainStart
  let vSeen = 0
  for (const [, v] of allPoints) vSeen = Math.max(vSeen, v)
  const yTop = Math.max(trend.bit_max || 15, vSeen, trend.max_valid || 0)

  const xOf = (t) =>
    PLOT.x0 +
    ((Math.min(domainEnd, Math.max(domainStart, t)) - t0) / span) *
      (PLOT.x1 - PLOT.x0)
  const yOf = (v) => PLOT.y0 - (v / yTop) * (PLOT.y0 - PLOT.y1)

  const xStep = niceStep(span, 6)
  const xTicks = []
  // Ticks align to absolute multiples of the step so labels read as real
  // timestamps (e.g. 1000.5, 1001.0) rather than t0+offset.
  const firstTick = Math.ceil((domainStart - 1e-9) / xStep) * xStep
  for (let i = 0; i < 64; i++) {
    const tickT = firstTick + i * xStep
    if (tickT > domainEnd + 1e-9) break
    xTicks.push({
      x: xOf(tickT),
      label: formatTimeTick(tickT, xStep),
      anchor: 'middle',
    })
  }
  if (!xTicks.length) {
    xTicks.push({
      x: xOf(domainStart),
      label: formatTimeTick(domainStart, xStep),
      anchor: 'start',
    })
  }
  xTicks[0].anchor = 'start'
  if (xTicks.length > 1) xTicks[xTicks.length - 1].anchor = 'end'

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

  // Gap boundaries and failure intervals are computed server-side from the
  // complete series: the plotted points are decimated, so deriving them from
  // the point spacing would invent gaps inside long runs and merge separate
  // failure episodes. Legacy payloads without those fields fall back to the
  // drawn series.
  const serverGaps = Array.isArray(trend.gaps)
  const gapPairs = serverGaps
    ? new Set(trend.gaps.map(([start, end]) => `${start}|${end}`))
    : null
  const fallbackLimit = serverGaps ? Infinity : gapLimit(allPoints)
  const isGapBetween = (prevT, curT) =>
    serverGaps ? gapPairs.has(`${prevT}|${curT}`) : curT - prevT > fallbackLimit

  // Slice the drawn points to the view domain. A synthetic hold point carries
  // the value from before the view's left edge (and to the right edge when the
  // next frame lies outside the view) so zoomed steps span the full plot.
  let startIdx = allPoints.findIndex((p) => p[0] >= domainStart)
  if (startIdx === -1) startIdx = allPoints.length
  const viewSamples = []
  let endIdx = startIdx
  for (
    let i = startIdx;
    i < allPoints.length && allPoints[i][0] <= domainEnd;
    i++
  ) {
    viewSamples.push(allPoints[i])
    endIdx = i + 1
  }
  const prevSample = startIdx > 0 ? allPoints[startIdx - 1] : null
  const nextSample = endIdx < allPoints.length ? allPoints[endIdx] : null

  const series = []
  const synthetic = []
  if (viewSamples.length) {
    const first = viewSamples[0]
    if (
      prevSample &&
      first[0] > domainStart &&
      !isGapBetween(prevSample[0], first[0])
    ) {
      series.push([domainStart, prevSample[1], prevSample[2], prevSample[3]])
      synthetic.push(true)
    }
    for (const point of viewSamples) {
      series.push([point[0], point[1], point[2], point[3]])
      synthetic.push(false)
    }
    const last = viewSamples[viewSamples.length - 1]
    if (
      nextSample &&
      last[0] < domainEnd &&
      !isGapBetween(last[0], nextSample[0])
    ) {
      series.push([domainEnd, last[1], last[2], last[3]])
      synthetic.push(true)
    }
  } else if (prevSample && nextSample) {
    // View lies inside the hold interval between two drawn samples.
    if (!isGapBetween(prevSample[0], nextSample[0])) {
      series.push([domainStart, prevSample[1], prevSample[2], prevSample[3]])
      synthetic.push(true)
      series.push([domainEnd, prevSample[1], prevSample[2], prevSample[3]])
      synthetic.push(true)
    }
  }

  const segmentGap = (index) => {
    if (synthetic[index] || synthetic[index - 1]) return false
    return isGapBetween(series[index - 1][0], series[index][0])
  }
  const segments = series.length ? [[series[0]]] : []
  for (let i = 1; i < series.length; i++) {
    if (segmentGap(i)) segments.push([series[i]])
    else segments[segments.length - 1].push(series[i])
  }
  const stepPaths =
    series.length > 1
      ? segments.map((segment) => stepPathD(segment, xOf, yOf))
      : []

  let gaps
  if (serverGaps) {
    gaps = []
    for (const [startT, endT, hold] of trend.gaps) {
      const clippedStart = Math.max(startT, domainStart)
      const clippedEnd = Math.min(endT, domainEnd)
      if (clippedEnd <= clippedStart) continue
      gaps.push({
        x1: xOf(clippedStart),
        x2: xOf(clippedEnd),
        y: yOf(hold),
        dt: endT - startT,
      })
    }
  } else {
    gaps = []
    for (let i = 1; i < series.length; i++) {
      if (!segmentGap(i)) continue
      const prev = series[i - 1]
      const cur = series[i]
      gaps.push({
        x1: xOf(prev[0]),
        x2: xOf(cur[0]),
        y: yOf(prev[1]),
        dt: cur[0] - prev[0],
      })
    }
  }

  let failSteps
  if (Array.isArray(trend.fail_steps)) {
    failSteps = []
    for (const [startT, value, endT] of trend.fail_steps) {
      const clippedStart = Math.max(startT, domainStart)
      const clippedEnd = Math.min(endT, domainEnd)
      if (clippedEnd <= clippedStart) continue
      failSteps.push({
        x1: xOf(clippedStart),
        x2: xOf(clippedEnd),
        y: yOf(value),
      })
    }
  } else {
    failSteps = []
    for (let i = 0; i < viewSamples.length; i++) {
      if (!viewSamples[i][2]) continue
      const t = viewSamples[i][0]
      let endT = t
      if (i + 1 < viewSamples.length) {
        if (!isGapBetween(t, viewSamples[i + 1][0])) {
          endT = viewSamples[i + 1][0]
        }
      } else if (
        nextSample &&
        !isGapBetween(t, nextSample[0]) &&
        t < domainEnd
      ) {
        endT = domainEnd
      }
      if (endT > t) {
        failSteps.push({
          x1: xOf(t),
          x2: xOf(Math.min(endT, domainEnd)),
          y: yOf(viewSamples[i][1]),
        })
      }
    }
  }

  const bandGeometry = (startT, endT) => {
    const clippedStart = Math.max(startT, domainStart)
    const clippedEnd = Math.min(endT, domainEnd)
    const bx = Math.min(xOf(clippedStart), PLOT.x1 - 2)
    const width = Math.max(
      2,
      Math.min(PLOT.x1 - bx, xOf(Math.max(clippedStart, clippedEnd)) - bx),
    )
    return { x: bx, width }
  }
  let errorBands
  if (Array.isArray(trend.error_bands)) {
    errorBands = []
    for (const [startT, endT] of trend.error_bands) {
      if (endT < domainStart || startT > domainEnd) continue
      errorBands.push(bandGeometry(startT, endT))
    }
  } else {
    errorBands = []
    let bandStart = null
    let bandEnd = null
    let prevFail = -2
    for (let i = 0; i < viewSamples.length; i++) {
      if (!viewSamples[i][2]) continue
      const t = viewSamples[i][0]
      let endT = t
      if (i + 1 < viewSamples.length) {
        if (!isGapBetween(t, viewSamples[i + 1][0])) {
          endT = viewSamples[i + 1][0]
        }
      } else if (
        nextSample &&
        !isGapBetween(t, nextSample[0]) &&
        t < domainEnd
      ) {
        endT = domainEnd
      }
      if (bandStart !== null && prevFail === i - 1 && bandEnd === t) {
        bandEnd = endT
      } else {
        if (bandStart !== null) {
          errorBands.push(bandGeometry(bandStart, bandEnd))
        }
        bandStart = t
        bandEnd = endT
      }
      prevFail = i
    }
    if (bandStart !== null) {
      errorBands.push(bandGeometry(bandStart, bandEnd))
    }
  }

  const sampleDots =
    viewSamples.length > 1 && viewSamples.length <= SAMPLE_DOT_LIMIT
      ? viewSamples
          .filter((p) => !p[2])
          .map(([t, v]) => ({ x: xOf(t), y: yOf(v), t, v }))
      : []
  const errDots = viewSamples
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
  const single = viewSamples.length === 1 && series.length === 1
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
    viewStart: domainStart,
    viewEnd: domainEnd,
    dataStart: Number.isFinite(trend.t0) ? trend.t0 : allPoints[0][0],
    dataEnd: Number.isFinite(trend.tspan)
      ? (Number.isFinite(trend.t0) ? trend.t0 : allPoints[0][0]) + trend.tspan
      : allPoints[allPoints.length - 1][0],
    vmax: yTop,
    singlePoint: single,
    singleX: single ? xOf(viewSamples[0][0]) : null,
    singleY: single ? yOf(viewSamples[0][1]) : null,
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
