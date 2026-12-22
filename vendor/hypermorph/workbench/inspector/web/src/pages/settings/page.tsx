import { TextQuote } from 'lucide-react'

import { PageBody, PageHeader } from '@/shell/page-chrome'

import { CONTROL_GROUPS } from './control-groups'
import { Controls } from './controls'
import { SETTING_GROUPS } from './group'
import { Reset } from './reset'
import { Sample } from './sample'
import { Section } from './section'

const SAMPLE = { id: 'sample', title: '示例', icon: TextQuote }

/** 旋钮的几组在前，每个应用都有，位置处处一样；应用自己的几组在后。 */
const OUTLINE = [...CONTROL_GROUPS, SAMPLE, ...SETTING_GROUPS]

export default function Page() {
  return (
    <>
      <PageHeader />
      <PageBody outline={OUTLINE} className="space-y-12">
        <Controls />
        <Sample id={SAMPLE.id} title={SAMPLE.title} />
        <Reset />
        {SETTING_GROUPS.map(({ id, title, Component }) => (
          <Section key={id} id={id} title={title}>
            <Component />
          </Section>
        ))}
      </PageBody>
    </>
  )
}
