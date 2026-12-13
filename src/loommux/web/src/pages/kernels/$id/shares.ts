/**
 * 上下排时两块各自最多多高：这一格的高减去它的第一行、两个名字行与几处间隔（合 9.25rem），代码三成半，输出六成半。框不伸到看得见的
 * 地方以外，正在长的输出才真的看得到最新几行。
 */
export const SHARES = {
  code: 'group-data-[compare=stacked]/compare:max-h-[max(5rem,(100cqh-9.25rem)*0.35)]',
  output: 'group-data-[compare=stacked]/compare:max-h-[max(8rem,(100cqh-9.25rem)*0.65)]',
}
