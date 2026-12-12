import { Inspector } from '@/inspector'
import { useOpen } from '@/route'
import { PageBody, PageHeader } from '@/shell/page-chrome'

export default function Page() {
  const open = useOpen()
  return (
    <>
      <PageHeader />
      <PageBody>
        <Inspector open={open} />
      </PageBody>
    </>
  )
}
