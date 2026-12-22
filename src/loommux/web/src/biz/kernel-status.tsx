/* 一台 kernel 的状态：要人看见的（在执行、不在了）有颜色，其余退到次要色。 */
const TONES: Record<string, string> = {
  busy: 'text-info-foreground',
  dead: 'text-destructive-foreground',
  failed: 'text-destructive-foreground',
}

export function KernelStatus({ status, children }: { status: string | null; children: string }) {
  return (
    <span
      className={`inline-flex items-center gap-1.5 ${TONES[status ?? ''] ?? 'text-muted-foreground'}`}
    >
      {status === 'busy' && (
        <span aria-hidden="true" data-slot="dot" className="bg-info size-1.5 rounded-full" />
      )}
      {children}
    </span>
  )
}
