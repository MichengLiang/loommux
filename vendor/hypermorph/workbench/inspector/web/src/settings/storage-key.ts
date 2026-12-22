/*
 * 这个应用在 localStorage 里的前缀。设置与侧栏几何的键都由它派生：同一台机器上拷走壳的几个应用，
 * 各有自己的设置与家具，拷走的应用只改这一行。它是一个文件而不走组合根，因为首帧脚本在构建期
 * 就要读 STORAGE_KEY（vite-plugins/first-paint.ts）。
 */
const NAMESPACE = 'hypermorph-inspector'

export const STORAGE_KEY = `${NAMESPACE}:settings`
export const SHELL_KEY = `${NAMESPACE}:shell`
/** 一处分栏的宽度（shell/split.tsx），name 是那一处自己的名字。 */
export const splitKey = (name: string) => `${NAMESPACE}:split:${name}`
