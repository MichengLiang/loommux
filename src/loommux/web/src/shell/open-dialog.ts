/**
 * 打开着的对话框或抽屉，也就是人多半正在里面写东西。提示条的角色在 Base UI 里也是 dialog，它自己浮出来、可以一直留着，
 * 不算（showhouse 的 02 号书 :ref:`提示条`）。
 */
export const OPEN_DIALOG = ':is([role="dialog"], [role="alertdialog"]):not([data-slot="toast"])'
