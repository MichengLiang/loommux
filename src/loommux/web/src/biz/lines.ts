/*
 * 「看得见的行」怎么数。输出那一栏报「N 行」，很长的输出数「前面还有 N 行」「后面还有 N 行」，数的是同一件事：读者数的是
 * 显示出来的行，不是 \n 的个数——末尾那一个换行只是最后一行的收尾，不多算一行。
 *
 * 这不是分行的通用答案：Python 的 splitlines 还在 \r、\x0b、\x0c 上断行，这里只认 \n。数的都是人看得见的原文，
 * 那里的换行就是 \n；真要按 Python 的语义分行时，别借这一个。
 */
export function lines(text: string): string[] {
  // 空串是零行；不特判的话 split 会给出一个空段，读者会看到「1 行」。
  if (text === '') return []
  const parts = text.split('\n')
  if (parts[parts.length - 1] === '') parts.pop()
  return parts
}
