import type { SettingControl, SettingsRoot } from '../control'

function apply(root: SettingsRoot, value: string) {
  // 只标状态，时长由 index.css 按 data-motion 置 0：写行内时长会压过系统偏好那一条。
  root.setAttribute('data-motion', value)
}

export const control = {
  kind: 'choice',
  key: 'motion',
  label: '动效',
  desc: '减弱时，开合与切换直接到位',
  section: '动效',
  order: 50,
  options: [
    { value: 'full', label: '完整' },
    { value: 'reduced', label: '减弱' },
  ],
  fallback: 'full',
  apply,
} satisfies SettingControl<string>
