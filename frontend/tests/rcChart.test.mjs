// node --test 单测:RC 趋势阶梯图几何(刻度/阶梯线/错误区/缺帧虚线/采样点)
// + 悬停定位。

import test from 'node:test'
import assert from 'node:assert/strict'

import {
  PLOT,
  SAMPLE_DOT_LIMIT,
  rcChartGeometry,
  rcReadout,
  rcSampleAt,
} from '../src/rcChart.js'

const trend = {
  signal: 'ACC_1_Counter',
  bit_max: 15,
  max_valid: 14,
  t0: 1000,
  tspan: 2.4,
  points: [
    [1000, 0, 0, ''],
    [1000.02, 1, 0, ''],
    [1000.04, 2, 0, ''],
    [1000.06, 15, 1, 'INVALID'], // 超过 max_valid
    [1000.08, 0, 0, ''],
    [1000.1, 1, 0, ''],
  ],
}

const xOf = (t, t0 = trend.t0, tspan = trend.tspan) =>
  PLOT.x0 + ((t - t0) / tspan) * (PLOT.x1 - PLOT.x0)
const yOf = (v, vmax = 15) => PLOT.y0 - (v / vmax) * (PLOT.y0 - PLOT.y1)
const close = (actual, expected, msg) =>
  assert.ok(
    Math.abs(actual - expected) < 0.11,
    `${msg}: ${actual} vs ${expected}`,
  )

test('rcChartGeometry 阶梯线按 H/V 跳变,保持到下一帧', () => {
  const geo = rcChartGeometry(trend)
  assert.ok(geo)
  assert.equal(geo.stepPaths.length, 1)
  const d = geo.stepPaths[0]
  assert.ok(d.startsWith('M 44.0 210.0'))
  assert.equal((d.match(/ H /g) || []).length, trend.points.length - 1)
  assert.equal((d.match(/ V /g) || []).length, trend.points.length - 1)
  assert.ok(!d.includes(' L '), d)
  const at15 = `H ${xOf(1000.06).toFixed(1)} V ${yOf(15).toFixed(1)}`
  assert.ok(d.includes(at15), d)
})

test('rcChartGeometry 错误点/红色阶梯/错误区间只取 fail=1 的帧', () => {
  const geo = rcChartGeometry(trend)
  assert.equal(geo.errDots.length, 1)
  assert.equal(geo.errDots[0].cat, 'INVALID')
  assert.equal(geo.errDots[0].v, 15)
  assert.equal(geo.failSteps.length, 1)
  close(geo.failSteps[0].x1, xOf(1000.06), 'fail start')
  close(geo.failSteps[0].x2, xOf(1000.08), 'fail end')
  close(geo.failSteps[0].y, yOf(15), 'fail y')
  assert.equal(geo.errorBands.length, 1)
  close(geo.errorBands[0].x, xOf(1000.06), 'band x')
  close(geo.errorBands[0].width, xOf(1000.08) - xOf(1000.06), 'band width')
})

test('rcChartGeometry 连续失败合并成一个错误区间', () => {
  const geo = rcChartGeometry({
    ...trend,
    points: [
      [1000, 0, 0, ''],
      [1001, 1, 0, ''],
      [1002, 1, 1, 'STALE'],
      [1003, 1, 1, 'STALE'],
      [1004, 2, 0, ''],
    ],
    tspan: 4,
  })
  assert.equal(geo.errorBands.length, 1)
  assert.equal(geo.failSteps.length, 2)
  close(geo.errorBands[0].x, xOf(1002, 1000, 4), 'band start')
  close(
    geo.errorBands[0].width,
    xOf(1004, 1000, 4) - xOf(1002, 1000, 4),
    'band width',
  )
})

test('rcChartGeometry 稀疏图输出每帧采样点,密集图跳过', () => {
  const geo = rcChartGeometry(trend)
  assert.equal(geo.sampleDots.length, 5) // 6 帧中 1 帧失败
  const many = []
  for (let i = 0; i < SAMPLE_DOT_LIMIT + 1; i++)
    many.push([1000 + i, i % 16, 0, ''])
  const dense = rcChartGeometry({ ...trend, points: many, tspan: many.length })
  assert.equal(dense.sampleDots.length, 0)
  assert.equal(dense.stepPaths.length, 1)
})

test('rcChartGeometry 阈值线画在 max_valid 高度', () => {
  const geo = rcChartGeometry(trend)
  assert.equal(geo.thresholdY, PLOT.y0 - (14 / 15) * (PLOT.y0 - PLOT.y1))
  assert.equal(geo.thresholdLabel, 'max_valid 14')
  // max_valid 达到 y_top 时不画(与底/顶重合无意义)
  assert.equal(rcChartGeometry({ ...trend, max_valid: 15 }).thresholdY, null)
  assert.equal(rcChartGeometry({ ...trend, max_valid: null }).thresholdY, null)
})

test('rcChartGeometry 4-bit counter 逐值 Y 轴,宽 counter 用 nice ticks', () => {
  const geo = rcChartGeometry(trend)
  assert.equal(geo.yTicks.length, 16)
  assert.deepEqual(
    geo.yTicks.map((tick) => tick.label),
    Array.from({ length: 16 }, (_, i) => String(i)),
  )
  assert.ok(geo.yTicks.every((tick) => tick.dense))
  assert.equal(geo.yTicks[0].y, PLOT.y0)
  const wide = rcChartGeometry({
    ...trend,
    bit_max: 255,
    max_valid: 250,
    points: [
      [1000, 0, 0, ''],
      [1001, 200, 0, ''],
    ],
    tspan: 1,
  })
  assert.ok(wide.yTicks.length < 16)
  assert.ok(wide.yTicks.every((tick) => !tick.dense))
  assert.ok(wide.yTicks.some((tick) => tick.label === '200'))
})

test('rcChartGeometry x 刻度覆盖整个 span 且端点对齐', () => {
  const geo = rcChartGeometry(trend)
  assert.equal(geo.xTicks[0].x, PLOT.x0)
  assert.equal(geo.xTicks[0].anchor, 'start')
  assert.equal(geo.xTicks[geo.xTicks.length - 1].anchor, 'end')
  assert.ok(
    geo.xTicks.every((tick) => tick.x >= PLOT.x0 && tick.x <= PLOT.x1),
    JSON.stringify(geo.xTicks.map((t) => t.x)),
  )
})

test('rcChartGeometry t0 很大时刻度仍在绘图区内(epoch trace)', () => {
  const geo = rcChartGeometry({ ...trend, t0: 1780499422.0369 })
  assert.ok(geo.xTicks.length >= 2)
  assert.ok(
    geo.xTicks.every((tick) => tick.x >= PLOT.x0 && tick.x <= PLOT.x1),
    JSON.stringify(geo.xTicks.map((t) => t.x)),
  )
  // 标签是相对 t0 的时间
  assert.equal(geo.xTicks[0].label, '0.0')
})

test('rcChartGeometry 缺帧间隔断开阶梯线并给虚线 hold', () => {
  const times = [0, 1, 2, 3, 40, 41, 42]
  const geo = rcChartGeometry({
    ...trend,
    t0: 0,
    tspan: 42,
    points: times.map((t, i) => [t, i % 15, 0, '']),
  })
  assert.equal(geo.gaps.length, 1)
  assert.equal(geo.gaps[0].dt, 37)
  assert.equal(geo.stepPaths.length, 2)
  close(geo.gaps[0].x1, xOf(3, 0, 42), 'gap start')
  close(geo.gaps[0].x2, xOf(40, 0, 42), 'gap end')
  close(geo.gaps[0].y, yOf(3), 'gap hold y')
})

test('rcChartGeometry 空数据与单点', () => {
  assert.equal(rcChartGeometry(null), null)
  assert.equal(rcChartGeometry({ ...trend, points: [] }), null)
  const single = rcChartGeometry({
    ...trend,
    points: [[1000, 7, 0, '']],
    tspan: 0,
  })
  assert.equal(single.singlePoint, true)
  assert.equal(single.stepPaths.length, 0)
  assert.equal(single.sampleDots.length, 0)
  assert.equal(single.errDots.length, 0)
  assert.equal(single.singleX, PLOT.x0)
  close(single.singleY, yOf(7), 'single y')
})

test('rcSampleAt 阶梯语义命中/夹逼/边界', () => {
  const pts = trend.points
  assert.equal(rcSampleAt(pts, 1000.04)[1], 2) // 精确命中
  assert.equal(rcSampleAt(pts, 1000.049)[1], 2) // 保持到下一帧前
  assert.equal(rcSampleAt(pts, 1000.059)[1], 2)
  assert.equal(rcSampleAt(pts, 1000.06)[1], 15) // 跳变时刻取新帧
  assert.equal(rcSampleAt(pts, 999)[1], 0) // 下界夹逼
  assert.equal(rcSampleAt(pts, 2000)[1], 1) // 上界夹逼
  assert.equal(rcSampleAt([], 1), null)
  assert.equal(rcSampleAt(null, 1), null)
})

test('rcReadout 带信号名与错误类别', () => {
  assert.equal(
    rcReadout('ACC_1', 1001.16, 13, ''),
    'ACC_1 · t=1001.1600s · value=13',
  )
  assert.equal(
    rcReadout('ACC_1', 1001.16, 13, 'STALE'),
    'ACC_1 · t=1001.1600s · value=13 · STALE',
  )
})
