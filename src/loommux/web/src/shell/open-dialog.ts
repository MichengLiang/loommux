/** 提示条。它的角色在 Base UI 里也是 dialog，可它自己浮出来、可以一直留着，点了里面的链接就收走。 */
export const NOTICE = '[data-slot="toast"]'

/** 窄屏的导航抽屉，角色也是 dialog。里面没有要写的，从它里面换一页时它也还开着。 */
export const NAV_DRAWER = '[data-slot="sidebar"][data-mobile="true"]'

/** 打开着的对话框，也就是人多半正在里面写东西（showhouse 的 02 号书 :ref:`提示条` :ref:`服务换了新的一份`）。 */
export const OPEN_DIALOG = `:is([role="dialog"], [role="alertdialog"]):not(${NOTICE}, ${NAV_DRAWER})`
