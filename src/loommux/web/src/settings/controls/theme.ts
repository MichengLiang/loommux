import type { SettingControl, SettingsRoot } from '../control'

function apply(root: SettingsRoot, value: string) {
  root.classList.toggle(
    'dark',
    value === 'dark' ||
      (value === 'system' && window.matchMedia('(prefers-color-scheme: dark)').matches),
  )
}

export const control = {
  kind: 'choice',
  key: 'theme',
  label: '主题',
  desc: '选“跟随系统”时，随系统的深浅色切换',
  section: '外观',
  order: 10,
  options: [
    { value: 'light', label: '浅色' },
    { value: 'dark', label: '深色' },
    { value: 'system', label: '跟随系统' },
  ],
  fallback: 'system',
  apply,
} satisfies SettingControl<string>
