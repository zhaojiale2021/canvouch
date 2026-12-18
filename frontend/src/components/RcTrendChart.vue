<template>
  <div class="trend-card">
    <button
      type="button"
      class="trend-head"
      :aria-expanded="!collapsed"
      @click="collapsed = !collapsed"
    >
      <span class="arrow" :class="{ closed: collapsed }">&#9660;</span>
      <span class="mono id">{{ trend.frame_id_hex }}</span>
      <span class="mono name">{{ trend.signal }}</span>
      <span class="muted">({{ trend.frame_name }})</span>
      <el-tag v-if="trend.channel" size="small" type="info" class="tag-gap">
        CH{{ trend.channel }}
      </el-tag>
      <span class="muted stats">
        <template v-if="trend.errors">
          错误: <span class="fail-text">{{ trend.errors }}</span> 帧 /
          <span class="fail-text">{{ trend.episodes }}</span> 段
        </template>
        <template v-else><span class="pass-text">错误: 0</span></template>
        · 采样: {{ trend.samples }}
      </span>
    </button>
    <div v-show="!collapsed" class="trend-body">
      <template v-if="geo">
        <svg
          class="rc-svg"
          viewBox="0 0 1000 250"
          role="img"
          :aria-label="`${trend.signal} Rolling Counter 趋势图，拖动框选可局部放大`"
          @pointerdown="onPointerDown"
          @pointermove="onMove"
          @pointerup="onPointerUp"
          @pointercancel="cancelDrag"
          @pointerleave="onLeave"
          @dblclick="onDoubleClick"
        >
          <template v-for="tick in geo.yTicks" :key="'gy' + tick.y">
            <line class="rc-grid" x1="44" :y1="tick.y" x2="984" :y2="tick.y" />
            <text
              class="rc-tick"
              :class="{ 'rc-tick-dense': tick.dense }"
              x="38"
              :y="tick.y + 3"
              text-anchor="end"
            >
              {{ tick.label }}
            </text>
          </template>
          <template
            v-for="tick in geo.xTicks"
            :key="'gx' + tick.x + tick.label"
          >
            <line class="rc-grid" :x1="tick.x" y1="14" :x2="tick.x" y2="210" />
            <text
              class="rc-tick"
              :x="tick.x"
              y="224"
              :text-anchor="tick.anchor"
            >
              {{ tick.label }}
            </text>
          </template>
          <text class="rc-tick" x="984" y="242" text-anchor="end">t/s</text>
          <rect
            v-for="(band, i) in geo.errorBands"
            :key="'b' + i"
            class="rc-err-band"
            :x="band.x"
            y="14"
            :width="band.width"
            height="196"
          />
          <line
            v-if="geo.thresholdY !== null"
            class="rc-threshold"
            x1="44"
            :y1="geo.thresholdY"
            x2="984"
            :y2="geo.thresholdY"
          />
          <text
            v-if="geo.thresholdY !== null"
            class="rc-thr-label"
            x="984"
            :y="geo.thresholdY - 3"
            text-anchor="end"
          >
            {{ geo.thresholdLabel }}
          </text>
          <line class="rc-axis" x1="44" y1="210" x2="984" y2="210" />
          <line class="rc-axis" x1="44" y1="14" x2="44" y2="210" />
          <line
            v-for="(gap, i) in geo.gaps"
            :key="'g' + i"
            class="rc-gap"
            :x1="gap.x1"
            :y1="gap.y"
            :x2="gap.x2"
            :y2="gap.y"
          >
            <title>无帧间隔 {{ gap.dt.toFixed(3) }}s</title>
          </line>
          <circle
            v-if="geo.singlePoint && !geo.errDots.length"
            class="rc-sample-dot rc-sample-single"
            :cx="geo.singleX"
            :cy="geo.singleY"
            r="4"
          />
          <path
            v-for="(d, i) in geo.stepPaths"
            :key="'s' + i"
            class="rc-line"
            :d="d"
          />
          <line
            v-for="(seg, i) in geo.failSteps"
            :key="'f' + i"
            class="rc-step-fail"
            :x1="seg.x1"
            :y1="seg.y"
            :x2="seg.x2"
            :y2="seg.y"
          />
          <circle
            v-for="(dot, i) in geo.sampleDots"
            :key="'p' + i + '-' + dot.t"
            class="rc-sample-dot"
            :cx="dot.x"
            :cy="dot.y"
            r="2.6"
          />
          <circle
            v-for="(dot, i) in geo.errDots"
            :key="'e' + i + '-' + dot.t"
            class="rc-err-dot"
            :cx="dot.x"
            :cy="dot.y"
            r="4"
            :data-cat="dot.cat"
          >
            <title>
              {{ trend.signal }} · t={{ dot.t.toFixed(6) }}s · value={{ dot.v }}
              ·
              {{ dot.cat }}
            </title>
          </circle>
          <line
            v-if="crossX !== null"
            class="rc-crosshair"
            :x1="crossX"
            y1="14"
            :x2="crossX"
            y2="210"
          />
          <rect
            v-if="zoomRect"
            class="rc-zoom-sel"
            :x="zoomRect.x"
            y="14"
            :width="zoomRect.width"
            height="196"
          />
        </svg>
        <div
          class="rc-readout"
          :style="{ visibility: readout ? 'visible' : 'hidden' }"
        >
          {{ readout }}
        </div>
        <div class="rc-foot">
          <div class="rc-note mono">
            视图 t = {{ geo.t0.toFixed(6) }} ~
            {{ (geo.t0 + geo.span).toFixed(6) }}s · 跨度
            {{ geo.span.toFixed(6) }}s · 拖动框选放大 · 双击重置
          </div>
          <button v-if="zoom" type="button" class="rc-reset" @click="resetZoom">
            重置缩放
          </button>
        </div>
      </template>
    </div>
  </div>
</template>

<script setup>
// 一张 RC 趋势阶梯图:几何在 rcChart.js(纯函数);悬停走 rAF 节流,
// 按阶梯语义在有序 points 上二分找当前保持的采样点(无逐次 DOM 扫描)。
// 在图上拖动框选一段绝对时间范围即可局部放大,双击或按钮重置。
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { PLOT, rcChartGeometry, rcSampleAt, rcReadout } from '../rcChart.js'

const props = defineProps({
  trend: { type: Object, required: true },
})

const collapsed = ref(props.trend.errors === 0) // 有错误的默认展开
const readout = ref('')
const crossX = ref(null)
const zoom = ref(null)
const dragStart = ref(null)
const dragNow = ref(null)
let raf = 0

// 同一 key 的组件会被下一次校验复用:错误状态变化时恢复默认展开/折叠。
watch(
  () => props.trend.errors,
  (errors) => {
    collapsed.value = errors === 0
  },
)

watch(
  () => props.trend,
  () => {
    zoom.value = null
    dragStart.value = null
    dragNow.value = null
    readout.value = ''
    crossX.value = null
  },
)

const geo = computed(() => rcChartGeometry(props.trend, zoom.value))

const zoomRect = computed(() => {
  if (!dragStart.value || !dragNow.value) return null
  const x = Math.min(dragStart.value.vx, dragNow.value.vx)
  const width = Math.abs(dragStart.value.vx - dragNow.value.vx)
  return width >= 2 ? { x, width } : null
})

function eventVx(evt, svg) {
  const rect = svg.getBoundingClientRect()
  if (!rect.width) return null
  const vx = ((evt.clientX - rect.left) / rect.width) * 1000
  return Math.min(PLOT.x1, Math.max(PLOT.x0, vx))
}

function vxToTime(vx) {
  const g = geo.value
  if (!g) return null
  return g.t0 + ((vx - PLOT.x0) / (PLOT.x1 - PLOT.x0)) * g.span
}

function onPointerDown(evt) {
  if (evt.button !== 0 || !geo.value) return
  const svg = evt.currentTarget
  const vx = eventVx(evt, svg)
  if (vx === null) return
  if (raf) {
    cancelAnimationFrame(raf)
    raf = 0
  }
  dragStart.value = { vx, pointerId: evt.pointerId }
  dragNow.value = { vx }
  readout.value = ''
  crossX.value = null
  try {
    svg.setPointerCapture(evt.pointerId)
  } catch {
    // 不支持 pointer capture 时仍可在图内拖动。
  }
  evt.preventDefault()
}

function onMove(evt) {
  if (dragStart.value) {
    const vx = eventVx(evt, evt.currentTarget)
    if (vx !== null) dragNow.value = { vx }
    return
  }
  if (raf) return
  // currentTarget 只在事件派发期间有效,rAF 回调里要先用局部量接住
  const svg = evt.currentTarget
  const clientX = evt.clientX
  raf = requestAnimationFrame(() => {
    raf = 0
    if (!svg || !geo.value) return
    const rect = svg.getBoundingClientRect()
    if (!rect.width) return
    const vx = ((clientX - rect.left) / rect.width) * 1000
    const clamped = Math.min(PLOT.x1, Math.max(PLOT.x0, vx))
    const t =
      geo.value.t0 +
      ((clamped - PLOT.x0) / (PLOT.x1 - PLOT.x0)) * geo.value.span
    const point = rcSampleAt(props.trend.points, t)
    if (!point) return
    readout.value = rcReadout(props.trend.signal, point[0], point[1], point[3])
    const px =
      PLOT.x0 +
      ((Math.min(geo.value.viewEnd, Math.max(geo.value.viewStart, point[0])) -
        geo.value.t0) /
        geo.value.span) *
        (PLOT.x1 - PLOT.x0)
    crossX.value = Math.min(PLOT.x1, Math.max(PLOT.x0, px))
  })
}

function releaseCapture(svg, pointerId) {
  try {
    if (svg?.hasPointerCapture?.(pointerId))
      svg.releasePointerCapture(pointerId)
  } catch {
    // 忽略已释放的 pointer capture。
  }
}

function cancelDrag() {
  dragStart.value = null
  dragNow.value = null
}

function onPointerUp(evt) {
  const start = dragStart.value
  if (!start) return
  const svg = evt.currentTarget
  releaseCapture(svg, start.pointerId)
  const vx = eventVx(evt, svg)
  cancelDrag()
  if (vx === null || Math.abs(vx - start.vx) < 6) return
  const startTime = vxToTime(Math.min(start.vx, vx))
  const endTime = vxToTime(Math.max(start.vx, vx))
  if (startTime === null || endTime === null || !(endTime > startTime)) return
  zoom.value = { start: startTime, end: endTime }
  readout.value = ''
  crossX.value = null
}

function onDoubleClick() {
  if (zoom.value) resetZoom()
}

function resetZoom() {
  zoom.value = null
  readout.value = ''
  crossX.value = null
}

function onLeave() {
  if (dragStart.value) return
  if (raf) {
    cancelAnimationFrame(raf)
    raf = 0
  }
  readout.value = ''
  crossX.value = null
}

onBeforeUnmount(() => {
  if (raf) cancelAnimationFrame(raf)
})
</script>

<style scoped>
.trend-card {
  background: var(--cv-surface);
  border: 1px solid var(--cv-border);
  border-radius: var(--cv-radius);
  margin-bottom: 10px;
  overflow: hidden;
}

.trend-head {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  padding: 10px 14px;
  border: 0;
  background: transparent;
  color: var(--cv-text-soft);
  font-family: inherit;
  text-align: left;
  cursor: pointer;
  user-select: none;
  font-size: 13px;
  transition: background 0.15s ease;
}

.trend-head:hover {
  background: var(--cv-surface-2);
}

.trend-head:focus-visible {
  outline: 2px solid var(--cv-accent);
  outline-offset: -2px;
}

.trend-head .id {
  font-weight: 600;
  color: var(--cv-text);
  min-width: 64px;
}

.trend-head .name {
  font-weight: 600;
  color: var(--cv-text);
}

.trend-head .stats {
  margin-left: auto;
}

.arrow {
  transition: transform 0.2s;
  color: var(--cv-muted);
  font-size: 11px;
}

.arrow.closed {
  transform: rotate(-90deg);
}

.trend-body {
  position: relative;
  padding: 10px 12px 4px;
  border-top: 1px solid var(--cv-border);
  background: var(--cv-surface-2);
}

.rc-svg {
  width: 100%;
  height: auto;
  display: block;
  cursor: crosshair;
  touch-action: none;
  user-select: none;
}

.rc-line {
  fill: none;
  stroke: var(--cv-data);
  stroke-width: 2;
  stroke-linejoin: miter;
  stroke-linecap: butt;
}

.rc-step-fail {
  stroke: var(--cv-danger);
  stroke-width: 2.4;
}

.rc-err-band {
  fill: var(--cv-danger);
  opacity: var(--cv-band-opacity);
}

.rc-zoom-sel {
  fill: var(--cv-accent);
  fill-opacity: 0.16;
  stroke: var(--cv-accent);
  stroke-width: 1;
  stroke-dasharray: 4 3;
  pointer-events: none;
}

.rc-gap {
  stroke: var(--cv-muted);
  stroke-width: 1.2;
  stroke-dasharray: 4 4;
}

.rc-sample-dot {
  fill: var(--cv-data);
  stroke: var(--cv-surface-2);
  stroke-width: 1;
}

.rc-sample-single {
  stroke-width: 2;
}

.rc-grid {
  stroke: var(--cv-grid);
  stroke-width: 1;
}

.rc-axis {
  stroke: var(--cv-border-strong);
  stroke-width: 1;
}

.rc-tick {
  fill: var(--cv-muted);
  font-size: 11px;
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
}

.rc-tick-dense {
  font-size: 11px;
}

.rc-threshold {
  stroke: var(--cv-warning);
  stroke-width: 1;
  stroke-dasharray: 5 4;
}

.rc-thr-label {
  fill: var(--cv-warning);
  font-size: 11px;
  font-family: var(--font-mono);
}

.rc-err-dot {
  fill: var(--cv-danger);
  stroke: var(--cv-surface-2);
  stroke-width: 2;
  cursor: default;
}

.rc-crosshair {
  stroke: var(--cv-text-soft);
  stroke-width: 1;
  pointer-events: none;
}

.rc-readout {
  position: absolute;
  top: 16px;
  right: 20px;
  font-size: 12px;
  background: var(--cv-surface);
  border: 1px solid var(--cv-border-strong);
  color: var(--cv-text);
  padding: 4px 9px;
  border-radius: var(--cv-radius-sm);
  white-space: nowrap;
  max-width: 80%;
  overflow: hidden;
  text-overflow: ellipsis;
  pointer-events: none;
  font-family: var(--font-mono);
}

.rc-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  padding: 4px 4px 6px;
}

.rc-note {
  font-size: 12px;
  color: var(--cv-muted);
}

.rc-reset {
  min-height: 26px;
  padding: 4px 10px;
  border: 1px solid var(--cv-border-strong);
  border-radius: var(--cv-radius-sm);
  background: var(--cv-surface);
  color: var(--cv-text);
  font-family: var(--font-ui);
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}

.rc-reset:hover {
  border-color: var(--cv-accent);
  color: var(--cv-accent-strong);
  background: var(--cv-accent-soft);
}

.rc-reset:focus-visible {
  outline: 2px solid var(--cv-accent);
  outline-offset: 1px;
}

.fail-text {
  color: var(--cv-danger);
  font-weight: 600;
}

.pass-text {
  color: var(--cv-success);
}

.tag-gap {
  margin-left: 6px;
}
</style>
