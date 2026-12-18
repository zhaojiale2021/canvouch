// E2E 实验室组件冒烟测试(vitest + happy-dom):Range 布局一格、十六进制输入
// 归一化与 DataID 解析。后端计算逻辑由 Python 测试覆盖。

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import ElementPlus from 'element-plus'

import E2eLab from '../E2eLab.vue'
import { fetchE2EProfiles, runE2ELab } from '../../api.js'

vi.mock('../../api.js', () => ({
  fetchE2EProfiles: vi.fn(),
  runE2ELab: vi.fn(),
}))

const profiles = [
  {
    key: 'p04',
    name: 'Profile 4',
    crc_width: 32,
    preset: 'CRC32/AUTOSAR',
    range_mode: 'custom_range',
    range_start: 0,
    range_end: -1,
    header_crc_offset: 8,
    dataid_position: 'prepend',
    dataid_mode: 'both',
    dataid_nibble_offset: -1,
    length_field: [0, 2],
    dataid_field: [4, 4],
  },
  {
    key: 'p01',
    name: 'Profile 1',
    crc_width: 8,
    preset: 'CRC8/SAE-J1850-ZERO',
    range_mode: '',
    range_start: 0,
    range_end: -1,
    header_crc_offset: 0,
    dataid_position: 'prepend',
    dataid_mode: 'both',
    dataid_nibble_offset: -1,
    length_field: null,
    dataid_field: null,
  },
]

async function mountLab() {
  const wrapper = mount(E2eLab, {
    global: { plugins: [ElementPlus] },
  })
  await flushPromises()
  return wrapper
}

describe('E2eLab', () => {
  beforeEach(() => {
    fetchE2EProfiles.mockResolvedValue({ profiles })
    runE2ELab.mockResolvedValue({
      action: 'protect',
      input_hex: '00 10 00 00',
      output_hex: '00 10 00 00',
      expected: null,
      actual: null,
      steps: [],
      layout: {
        crc_bytes: [0, 4],
        length_field: null,
        dataid_field: null,
        dataid_nibble_byte: null,
      },
    })
  })

  afterEach(() => {
    vi.clearAllMocks()
  })

  it('renders the resolved CRC range and inherit label', async () => {
    const wrapper = await mountLab()
    expect(wrapper.text()).toContain('custom_range 0..end of payload')
    await wrapper
      .findAll('.profile-chip')
      .find((chip) => chip.text().includes('Profile 1'))
      .trigger('click')
    expect(wrapper.text()).toContain('inherit')
  })

  it('normalizes separated hex input and parses a prefixed DataID', async () => {
    const wrapper = await mountLab()
    const inputs = wrapper.findAll('input')
    const dataidInput = inputs.find(
      (input) => input.attributes('placeholder') || '',
    )
    expect(dataidInput).toBeTruthy()
    await wrapper.find('textarea').setValue('00,10;00-00')
    const dataidField = wrapper
      .findAll('input')
      .find((input) =>
        (input.attributes('placeholder') || '').includes('0x1234'),
      )
    await dataidField.setValue('0x1234')
    await wrapper
      .findAll('button')
      .find((button) => button.text() === '计算保护')
      .trigger('click')
    await flushPromises()
    expect(runE2ELab).toHaveBeenCalledWith(
      expect.objectContaining({
        data: '00 10 00 00',
        dataid: 0x1234,
        action: 'protect',
        profile: 'p04',
      }),
    )
  })
})
