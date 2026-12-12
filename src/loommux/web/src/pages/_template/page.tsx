/**
 * 样板：复制这个目录、改目录名，就是一页，做法见 docs/how-to/add-a-page.rst。
 * 下划线开头的目录不进注册表，这一份不会被画出来。
 */
import { PageBody, PageHeader } from '@/shell/page-chrome'
import { SectionHeading } from '@/shell/section-heading'

export default function Page() {
  return (
    <>
      <PageHeader />
      <PageBody className="space-y-10">
        <section>
          <SectionHeading>分组标题</SectionHeading>
          <div className="mt-4 rounded-xl border p-4 text-sm">内容</div>
        </section>
      </PageBody>
    </>
  )
}
