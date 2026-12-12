import { PageBody, PageHeader } from '@/shell/page-chrome'

import { Controls } from './controls'
import { Reset } from './reset'
import { Sample } from './sample'

export default function Page() {
  return (
    <>
      {/* plain：这一页短，读者来找某一行控件，用不着一条常驻的标题占掉 56px。 */}
      <PageHeader />
      <PageBody className="space-y-12">
        <Controls />
        <Sample />
        <Reset />
      </PageBody>
    </>
  )
}
