import type { SettingControl, SettingsRoot } from '../control'

function boot(root: SettingsRoot, value: number | null) {
  // 不限写 100%：一行排到所在那一栏的边。不写 none：这个变量还会进 max()、min()、calc()，none 在那里不成立，
  // 整条声明悄悄失效（W10）。
  root.style.setProperty('--app-measure', value === null ? '100%' : `${value}em`)
}

export const control = {
  kind: 'range',
  key: 'measure',
  label: '行宽',
  desc: '一行最多放多少字；拉到最右是不限，一行随窗口铺满',
  section: '阅读',
  order: 30,
  // em 相对当前字号，行宽才能一直按「字」计量。两端由屏幕定，不由审美定（W10）：20 字是 WCAG 1.4.10 要求内容可用的
  // 320px，100 字约是 1920 宽屏的正文栏；33 字是给没想过这件事的人的建议。
  min: 20,
  max: 100,
  step: 1,
  unit: '字',
  none: '不限',
  fallback: 33,
  apply: boot,
  boot,
} satisfies SettingControl
