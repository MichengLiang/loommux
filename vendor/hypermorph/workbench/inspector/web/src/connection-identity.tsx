import { useCaller } from '@/components/live/watching'

/*
 * 这一页的署名：操作者这一侧的状态，与观察流同住侧栏底部那一格（inspector.rst 的“东西各放在哪里”），不占正文。
 * 怎样换署名写在悬停与读屏的说明里：底部一格窄，常驻一行说明会挤掉观察的状态。
 */
export function ConnectionIdentity() {
  const caller = useCaller()
  const how = '署名用于命令记录；要换署名，请修改地址中的 caller 并重新加载页面。'
  return (
    <section aria-label="页面署名" title={how} className="min-w-0">
      <p className="break-all">
        当前署名：
        <span className="font-medium text-foreground">
          {caller === null ? '未署名' : caller === '' ? '空字符串' : caller}
        </span>
      </p>
      <p className="sr-only">{how}</p>
    </section>
  )
}
