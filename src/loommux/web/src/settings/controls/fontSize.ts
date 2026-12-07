import type { SettingControl, SettingsRoot } from '../control'

function boot(root: SettingsRoot, value: number) {
  root.style.setProperty('--app-font-size', `${value}px`)
}

export const control = {
  kind: 'range',
  key: 'fontSize',
  label: '字号',
  desc: '全站按比例缩放',
  section: '阅读',
  order: 20,
  // 中文正文的下限是 14px，所以从 14 起；根字号使 rem 整体缩放。
  min: 14,
  max: 20,
  step: 1,
  unit: 'px',
  fallback: 16,
  apply: boot,
  boot,
} satisfies SettingControl
