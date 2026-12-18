// RcTrendChart 组件冒烟测试(vitest + happy-dom):
// 拖动框选局部放大、双击/按钮重置、横轴显示实际时间戳。

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'

import RcTrendChart from '../RcTrendChart.vue'

const trend = {
  frame_id: 0x421,
  frame_id_hex: '0x421',
  frame_name: 'FrameB',
  channel: 1,
  signal: 'RC_FAIL',
  points: [
    [1000, 0, 0, ''],
    [1020, 1, 0, ''],
    [1040, 2, 0, ''],
    [1060, 3, 1, 'STALE'],
    [1080, 4, 0, ''],
    [1100, 5, 0, ''],
  ],
  t0: 1000,
  tspan: 100,
  bit_max: 7,
  max_valid: 6,
  samples: 6,
  errors: 1,
  episodes: 1,
}

function mountChart() {
  return mount(RcTrendChart, {
    props: { trend },
    global: { plugins: [ElementPlus] },
  })
}

describe('RcTrendChart', () => {
  beforeEach(() => {
    // 固定 SVG 像素宽度,让 clientX 直接映射到 viewBox 的 x(0..1000)。
    vi.spyOn(Element.prototype, 'getBoundingClientRect').mockReturnValue({
      left: 0,
      top: 0,
      right: 1000,
      bottom: 250,
      width: 1000,
      height: 250,
      x: 0,
      y: 0,
      toJSON: () => ({}),
    })
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('横轴刻度标签使用实际时间戳', () => {
    const wrapper = mountChart()
    const labels = wrapper.findAll('.rc-tick').map((node) => node.text())
    expect(labels).toEqual(expect.arrayContaining(['1000', '1020', '1100']))
    wrapper.unmount()
  })

  it('拖动框选局部放大,双击或按钮重置', async () => {
    const wrapper = mountChart()
    const svg = wrapper.find('svg.rc-svg')
    expect(wrapper.find('.rc-reset').exists()).toBe(false)

    // x0=44 -> t=1000;x=514 -> t=1050,选中 [1000, 1050]。
    await svg.trigger('pointerdown', {
      button: 0,
      pointerId: 1,
      clientX: 44,
    })
    await svg.trigger('pointermove', { pointerId: 1, clientX: 514 })
    expect(wrapper.find('.rc-zoom-sel').exists()).toBe(true)
    await svg.trigger('pointerup', { pointerId: 1, clientX: 514 })

    expect(wrapper.find('.rc-reset').exists()).toBe(true)
    expect(wrapper.find('.rc-note').text()).toContain(
      '视图 t = 1000.000000 ~ 1050.000000s',
    )
    expect(wrapper.find('.rc-note').text()).toContain('跨度 50.000000s')
    const labels = wrapper.findAll('.rc-tick').map((node) => node.text())
    expect(labels).not.toContain('1100')

    await svg.trigger('dblclick')
    expect(wrapper.find('.rc-reset').exists()).toBe(false)
    expect(wrapper.find('.rc-note').text()).toContain('跨度 100.000000s')

    // 再次放大后用按钮重置。
    await svg.trigger('pointerdown', {
      button: 0,
      pointerId: 1,
      clientX: 44,
    })
    await svg.trigger('pointerup', { pointerId: 1, clientX: 300 })
    expect(wrapper.find('.rc-reset').exists()).toBe(true)
    await wrapper.find('.rc-reset').trigger('click')
    expect(wrapper.find('.rc-reset').exists()).toBe(false)
    wrapper.unmount()
  })
})
