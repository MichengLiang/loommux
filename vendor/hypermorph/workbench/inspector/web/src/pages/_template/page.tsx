/**
 * 模板 —— 复制这个目录，改个名字，就是一页。
 *
 * 目录名就是 URL 的 hash；meta.ts 拥有顺序、标题、图标、说明与页头种类。
 * registry 自动装配 meta.ts 与 page.tsx，不需要修改壳或 App.tsx。
 *
 * 这个目录本身不会被渲染：下划线是「这是样板，不是页面」。
 *
 * meta.header 的四类各有各的用处，别一律用 sticky：
 *   plain          短页面，标题跟着内容滚走
 *   sticky         长文档，滚到一半也知道这是哪一页
 *   sticky-actions 列表页，页级动作放 actions（它改的是这一页的内容）
 *   tabs           多面页，把分面切换器放 nav（h1 会自动收进 sr-only）
 * 新页面会自动进入页头验收。扩展页头种类时，要同步契约、门禁的种类集合和 README。
 *
 * 写的时候守三条：
 *   - 每节先给「问题」，再给「答案」。读者是为某个具体疑问来的。
 *   - 数字要数过。页面上写「不到 200 行」而实际 260 行，比不写更坏。
 *   - 否定要有本。「没选 X」必须给出它在你这里不成立的具体原因。
 */
import { PageBody, PageHeader } from '@/shell/page-chrome'

export default function Page() {
  return (
    <>
      <PageHeader />
      <PageBody className="space-y-12">
        <header>
          <h2 className="text-2xl font-semibold tracking-tight">这一页要回答什么</h2>
          <p className="text-muted-foreground mt-4 text-sm leading-relaxed">
            一两句话，说清读者的处境。不要介绍这个页面自己，直接说它解决的那件事。
          </p>
        </header>

        <section>
          <h3 className="text-sm font-medium tracking-[0.12em] text-muted-foreground uppercase">
            小节标题
          </h3>
          <div className="mt-4 rounded-xl border p-4">
            <p className="text-sm">内容。</p>
          </div>
        </section>
      </PageBody>
    </>
  )
}
