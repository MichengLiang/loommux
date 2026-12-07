/* 一个对象上点名的几条命令，用 SDK 的 CommandControl 画：不可用的原因、确认与表单与检查器是同一份规则。 */
import { CommandControl } from '@/components/live/command-control'
import type { Live } from '@/components/live/use-live'

export function Commands({ live, names }: { live: Live; names: readonly string[] }) {
  const commands = (live.view?.commands ?? []).filter((command) => names.includes(command.name))
  if (commands.length === 0) return null
  return (
    <div className="flex flex-wrap items-start gap-2">
      {commands.map((command) => (
        <CommandControl key={command.name} command={command} live={live} />
      ))}
    </div>
  )
}
