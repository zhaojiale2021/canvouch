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
      <svg
        v-if="geo"
        class="rc-svg"
        viewBox="0 0 1000 250"
        @pointermove="onMove"
        @pointerleave="onLeave"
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
        <template v-for="tick in geo.xTicks" :key="'gx' + tick.x">
          <line class="rc-grid" :x1="tick.x" y1="14" :x2="tick.x" y2="210" />
          <text class="rc-tick" :x="tick.x" y="224" :text-anchor="tick.anchor">
            {{ tick.label }}
          </text>
        </template>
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
            {{ trend.signal }} · {{ dot.t.toFixed(6) }}s · value={{ dot.v }} ·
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
      </svg>
      <div
        class="rc-readout"
        :style="{ visibility: readout ? 'visible' : 'hidden' }"
      >
        {{ readout }}
      </div>
      <div class="rc-note mono">
        t0 = {{ trend.t0.toFixed(6) }}s · span {{ trend.tspan.toFixed(6) }}s ·
        阶梯线保持至下一帧
      </div>
    </div>
  </div>
</template>

<script setup>
// 一张 RC 趋势阶梯图:几何在 rcChart.js(纯函数);悬停走 rAF 节流,
// 按阶梯语义在有序 points 上二分找当前保持的采样点(无逐次 DOM 扫描)。
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { PLOT, rcChartGeometry, rcSampleAt, rcReadout } from '../rcChart.js'

const props = defineProps({
  trend: { type: Object, required: true },
})

const collapsed = ref(props.trend.errors === 0) // 有错误的默认展开
const readout = ref('')
const crossX = ref(null)
let raf = 0

// 同一 key 的组件会被下一次校验复用:错误状态变化时恢复默认展开/折叠。
watch(
  () => props.trend.errors,
  (errors) => {
    collapsed.value = errors === 0
  },
)

const geo = computed(() => rcChartGeometry(props.trend))

function onMove(evt) {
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
    const t =
      geo.value.t0 + ((vx - PLOT.x0) / (PLOT.x1 - PLOT.x0)) * geo.value.span
    const point = rcSampleAt(props.trend.points, t)
    if (!point) return
    readout.value = rcReadout(props.trend.signal, point[0], point[1], point[3])
    crossX.value =
      PLOT.x0 +
      ((point[0] - geo.value.t0) / geo.value.span) * (PLOT.x1 - PLOT.x0)
  })
}

function onLeave() {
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
  background: var(--cv-surface-2);
  border: 1px solid var(--cv-border);
  border-radius: 12px;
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
  background: rgba(255, 255, 255, 0.025);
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
}

.rc-svg {
  width: 100%;
  height: auto;
  display: block;
}

.rc-line {
  fill: none;
  stroke: var(--cv-accent);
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
  opacity: 0.1;
}

.rc-gap {
  stroke: var(--cv-muted);
  stroke-width: 1.2;
  stroke-dasharray: 4 4;
}

.rc-sample-dot {
  fill: var(--cv-accent);
  stroke: var(--cv-surface-2);
  stroke-width: 1;
}

.rc-sample-single {
  stroke-width: 2;
}

.rc-grid {
  stroke: var(--el-border-color-extra-light);
  stroke-width: 1;
}

.rc-axis {
  stroke: var(--cv-border-strong);
  stroke-width: 1;
}

.rc-tick {
  fill: var(--cv-muted);
  font-size: 10px;
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
}

.rc-tick-dense {
  font-size: 9px;
}

.rc-threshold {
  stroke: var(--cv-warning);
  stroke-width: 1;
}

.rc-thr-label {
  fill: var(--cv-muted);
  font-size: 9px;
  font-family: var(--font-mono);
}

.rc-err-dot {
  fill: var(--cv-danger);
  stroke: var(--cv-surface-2);
  stroke-width: 2;
  cursor: default;
}

.rc-crosshair {
  stroke: var(--cv-muted);
  stroke-width: 1;
}

.rc-readout {
  position: absolute;
  top: 16px;
  right: 20px;
  font-size: 11px;
  background: rgba(16, 21, 33, 0.92);
  border: 1px solid var(--cv-border);
  color: var(--cv-text);
  padding: 3px 8px;
  border-radius: 5px;
  white-space: nowrap;
  max-width: 80%;
  overflow: hidden;
  text-overflow: ellipsis;
  pointer-events: none;
  font-family: var(--font-mono);
}

.rc-note {
  font-size: 10px;
  color: var(--cv-muted);
  padding: 2px 4px 6px;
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
