import type { SettingControl, SettingsRoot } from '../control'

function boot(root: SettingsRoot, value: string) {
  // 只标状态，时长由 index.css 按 data-motion 置 0：写行内时长会压过系统偏好那一条。
  root.setAttribute('data-motion', value)
}

export const control = {
  kind: 'choice',
  key: 'motion',
  label: '动效强度',
  desc: '减弱只保留状态变化',
  section: '动效',
  order: 50,
  options: [
    { value: 'full', label: '完整' },
    { value: 'reduced', label: '减弱' },
  ],
  fallback: 'full',
  apply: boot,
  boot,
} satisfies SettingControl<string>
