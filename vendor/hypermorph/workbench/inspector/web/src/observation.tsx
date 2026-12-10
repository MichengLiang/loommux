import { ObservationStatus, useDirectory, useObservation } from '@/components/live/watching'

/*
 * 侧栏底部那一格：宿主此刻开着几个对象，这一页正在看其中几个，经的是哪一条观察流。整页只开一条流，
 * 面板开关只改声明（ObjectWatch 交出的 declaration）；这一格把它写出来，不必打开开发者工具。
 */
export function Observation() {
  const directory = useDirectory()
  const { declaration } = useObservation()
  return (
    <>
      <ObservationStatus />
      {directory && <span className="tabular-nums">宿主里 {directory.length} 个对象</span>}
      {declaration && (
        <span className="tabular-nums">
          正在看 {declaration.objects.length} 个
          {declaration.paused.length > 0 && ` · 暂停 ${declaration.paused.length} 个`}
        </span>
      )}
    </>
  )
}
