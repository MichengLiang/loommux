import { SectionHeading } from '@/shell/section-heading'

export function Sample({ id, title }: { id: string; title: string }) {
  return (
    <section id={id}>
      <SectionHeading>{title}</SectionHeading>
      {/* 框跟着文字一起窄。框比内容宽一倍时，眼睛要先跨过空白才知道从哪读。 */}
      <div className="mt-4 max-w-[var(--app-measure)] rounded-xl border p-6">
        <p className="text-sm leading-relaxed">
          昨天的评测报告缩成五条：检索的召回率比上周高了三个百分点；长文档的摘要仍会漏掉结尾的结论；代码类任务的通过率持平；平均每次运行的成本降到四美分；两次失败都出在日期格式上。
        </p>
        <p className="text-muted-foreground mt-4 text-sm leading-relaxed">
          Five takeaways from yesterday&apos;s eval: retrieval recall is up three points; long
          summaries still drop the closing conclusion; coding tasks hold steady; the average run now
          costs four cents; both failures came from date formats.
        </p>
      </div>
    </section>
  )
}
