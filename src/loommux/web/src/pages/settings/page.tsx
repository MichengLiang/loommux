import { PageBody, PageHeader } from '@/shell/page-chrome'

import { Controls } from './controls'
import { Reset } from './reset'
import { Sample } from './sample'

export default function Page() {
  return (
    <>
      {/*
        plain：这一页短，而且读者是来找某一行控件的——他不需要一个常驻的
        标题条占掉 56px。标题跟着内容滚走，正好。
      */}
      <PageHeader />
      <PageBody className="space-y-12">
        <header>
          <h2 className="text-2xl font-semibold tracking-tight">外观与排版</h2>
          <p className="text-muted-foreground mt-4 text-sm leading-relaxed">
            这几项只改根元素上的几个变量与标记，所有页面立即生效，刷新后保持。
            默认值是按中文阅读的经验给的建议：正文不小于 14px，行宽 33 字——中文超过 40 字一行，
            眼睛回行时容易丢行。合不合你的眼睛，拖一拖就知道。
          </p>
        </header>

        <Controls />
        <Sample />
        <Reset />
      </PageBody>
    </>
  )
}
