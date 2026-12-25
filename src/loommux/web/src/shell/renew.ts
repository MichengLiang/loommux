/** 这一页的入口，文件名带着内容的摘要：换了一份，名字就换。 */
const entry = () => document.querySelector<HTMLScriptElement>('script[type=module][src]')?.src

/** 服务器此刻发的，是不是已经不是这一份了；问不到就当还是。 */
async function isReplaced(): Promise<boolean> {
  const own = entry()
  if (!own) return false
  try {
    const answer = await fetch(location.pathname, { cache: 'no-store' })
    // 只比文件名，摘要就在里面：入口可以写成相对的地址，页面又可能挂在别人的子路径下，整段路径对不上。
    const name = new URL(own).pathname.split('/').at(-1)!
    return answer.ok && !(await answer.text()).includes(name)
  } catch {
    return false
  }
}

/**
 * 服务换了新的一份，还开着的旧页面自己换新（showhouse 的 02 号书 :ref:`服务换了新的一份`）。用到才取的那几块，旧名字已经没有了，
 * 取不到的那一处就缺着，也没有人说为什么。Vite 取不到时发 vite:preloadError；先问一句服务器是不是真换了，只是一次没有取到的不算。
 *
 * isBusy：此刻重新载入，会丢掉人手上的东西。那就不打断，等他换到别处、不忙了再换。组合根叫一次。
 */
export function renewWhenReplaced(isBusy: () => boolean) {
  let replaced = false
  const renew = () => {
    if (replaced && !isBusy()) location.reload()
  }
  window.addEventListener('vite:preloadError', () => {
    void isReplaced().then((now) => {
      replaced ||= now
      renew()
    })
  })
  // 换页的那一下，新的一页还没有画出来：等画好了再看忙不忙。
  window.addEventListener('hashchange', () => setTimeout(renew))
}
