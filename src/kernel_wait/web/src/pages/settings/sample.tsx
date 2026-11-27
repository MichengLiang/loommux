export function Sample() {
  return (
    <section>
      <h3 className="text-muted-foreground text-sm font-medium tracking-[0.12em] uppercase">
        示例
      </h3>
      <p className="text-muted-foreground mt-2 text-sm">
        下面这段就是上面的设置正在起作用的样子。改一项，这里立刻变。
      </p>
      {/* 框跟着文字一起窄。框比内容宽一倍时，眼睛要先跨过空白才知道从哪读。 */}
      <div className="mt-4 max-w-[var(--app-measure)] rounded-xl border p-6">
        <p className="text-sm leading-relaxed">
          这段文字的行宽是三十三字：中文一行超过四十字，眼睛回行时会丢行。
          你正在读的这一段，就是它算出来的结果。
        </p>
        <p className="text-muted-foreground mt-4 text-sm leading-relaxed">
          下面是同一行宽的英文：同样宽度，它能放的词数大约是中文的两倍。
          这就是两种文字的理想行宽不一样的原因。
        </p>
        <p className="text-muted-foreground mt-2 text-sm leading-relaxed">
          At the same measure, English fits about twice as many words as Chinese, which is why the
          recommended line length differs by script.
        </p>
      </div>
    </section>
  )
}
