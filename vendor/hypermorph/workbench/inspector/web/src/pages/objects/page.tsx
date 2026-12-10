import { Inspector } from '@/inspector'
import { useOpen } from '@/route'
import { PageBody, PageHeader } from '@/shell/page-chrome'

export default function Page() {
  const open = useOpen()
  return (
    <>
      <PageHeader />
      {/* 正文全给面板：一列的宽度是阅读的行宽，放得下几列就排几列，不受默认阅读列的上限。 */}
      <PageBody className="max-w-none">
        <Inspector open={open} />
      </PageBody>
    </>
  )
}
