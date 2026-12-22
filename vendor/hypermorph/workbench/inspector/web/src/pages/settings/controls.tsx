import { useSettings } from '@/settings/context'
import type { SettingControl } from '@/settings/control'
import { sameSetting } from '@/settings/schema'
import { Segmented } from '@/shell/segmented'

import { CONTROL_GROUPS } from './control-groups'
import { ListInput } from './list-input'
import { RangeInput } from './range-input'
import { Row } from './row'
import { Section } from './section'

/** 按种类画控件：choice 分段，list chips，range 滑块加数值框。 */
function Control({ control }: { control: SettingControl }) {
  const { settings, set } = useSettings()
  const value = settings[control.key]
  if (control.kind === 'list')
    return (
      <ListInput
        name={control.label}
        suggestions={control.suggestions}
        normalize={control.normalize}
        value={value as readonly string[]}
        onChange={(next) => set(control.key, next)}
      />
    )
  if (control.kind === 'range')
    return (
      <RangeInput
        name={control.label}
        min={control.min}
        max={control.max}
        step={control.step}
        unit={control.unit}
        none={control.none}
        value={value as number | null}
        onChange={(next) => set(control.key, next)}
      />
    )
  return (
    <Segmented
      name={control.label}
      options={control.options}
      value={value as string | number}
      onChange={(next) => set(control.key, next)}
    />
  )
}

function ControlRow({ control }: { control: SettingControl }) {
  const { settings } = useSettings()
  const value = settings[control.key]

  return (
    <Row
      label={control.label}
      desc={control.desc}
      changed={!sameSetting(value, control.fallback)}
      setting={control.key}
      kind={control.kind}
    >
      <Control control={control} />
    </Row>
  )
}

export function Controls() {
  return (
    <>
      {CONTROL_GROUPS.map(({ id, title, controls }) => (
        <Section key={id} id={id} title={title}>
          {controls.map((control) => (
            <ControlRow key={control.key} control={control} />
          ))}
        </Section>
      ))}
    </>
  )
}
