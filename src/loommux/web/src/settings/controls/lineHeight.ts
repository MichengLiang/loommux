import type { SettingControl, SettingsRoot } from '../control'

function boot(root: SettingsRoot, value: number) {
  root.style.setProperty('--app-line-height', String(value))
}

export const control = {
  kind: 'range',
  key: 'lineHeight',
  label: '行高',
  desc: '中文比拉丁更需要空气',
  section: '阅读',
  order: 40,
  min: 1.4,
  max: 2,
  step: 0.05,
  unit: '倍',
  fallback: 1.7,
  apply: boot,
  boot,
} satisfies SettingControl
